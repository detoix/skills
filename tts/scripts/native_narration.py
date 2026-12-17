"""VoxCPM2 native CLI adapter for narrate.py; settings stay in ignored runtime JSON."""
import hashlib
import json
from math import gcd
import os
from pathlib import Path
import subprocess
import tempfile

from voxcpm_tts import DEFAULT_CFG_VALUE, DEFAULT_INFERENCE_TIMESTEPS


REFERENCE_SAMPLE_RATE = 16_000


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def generate(args, voice, lines, index):
    import numpy as np
    import soundfile as sf

    config_path = args.native_config.resolve()
    cfg = json.loads(config_path.read_text(encoding='utf-8'))

    def resource(key):
        p = Path(cfg[key]).expanduser()
        p = (config_path.parent / p).resolve() if not p.is_absolute() else p
        if not p.is_file():
            raise ValueError(f'Native runtime resource missing: {key}')
        return p

    executable, base, acoustic = [resource(k) for k in ('executable', 'base_model', 'acoustic_model')]
    model_hashes = {'base': sha(base), 'acoustic': sha(acoustic)}
    executable_hash = sha(executable)
    cap = int(cfg.get('max_steps', 1000))
    steps = int(cfg.get('timesteps', DEFAULT_INFERENCE_TIMESTEPS))
    guidance = float(cfg.get('cfg', DEFAULT_CFG_VALUE))
    if cap < 1 or steps < 1:
        raise ValueError('Decode and solver step limits must be positive')
    required = cfg.get('backend_marker')
    options = ['--timesteps', str(steps), '--cfg', str(guidance), '--steps', str(cap)]
    models = [str(base), str(acoustic)]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    provenance = Path(args.provenance) if args.provenance else out / 'provenance.json'
    provenance.parent.mkdir(parents=True, exist_ok=True)
    records = json.loads(provenance.read_text()) if provenance.exists() else {'takes': {}}
    reference = voice.resolve()
    with tempfile.TemporaryDirectory(prefix='.native-', dir=out) as temp_dir:
        tmp = Path(temp_dir).resolve()
        cli_reference, converted = prepare_reference(reference, tmp, sf)
        ref_info = {'reference_file': str(reference), 'reference_sha256': sha(reference),
                    'reference_cli': converted}
        for line in lines:
            filename = f"output_{index[line['id']]:03d}.wav"
            command = [str(executable), '-t', line['input'], '-r', str(cli_reference),
                       '--seed', str(line['seed']), '-o', str(tmp / filename), *options, *models]
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(f"Native synthesis failed for {line['id']}:\n{result.stderr[-4000:]}")
            if required and required not in result.stderr + result.stdout:
                raise RuntimeError('Expected native backend was not confirmed')
            wav, dest = tmp / filename, out / filename
            audio, rate = sf.read(wav, dtype='float32')
            duration = len(audio) / rate
            if not len(audio) or not np.isfinite(audio).all() or not np.any(audio):
                raise ValueError(f"Native output for {line['id']} is empty, silent or nonfinite")
            # Each acoustic patch represents 0.16 seconds; a capped take needs review.
            if duration >= (cap - 1) * 0.16:
                raise ValueError(f"Native output for {line['id']} reached the decode cap; increase max_steps")
            os.replace(wav, dest)
            records['takes'][line['id']] = {
                'file': os.path.relpath(dest), 'sha256': sha(dest), 'text': line['say'],
                'direction': line.get('direction'), 'source': 'narrate.py/native',
                'generation': {'model': 'VoxCPM2 GGUF', 'model_sha256': model_hashes,
                               'engine_sha256': executable_hash, 'mode': 'controllable cloning',
                               'invocation': 'per-line CLI', **ref_info, 'seed': line['seed'],
                               'control': line['direction'], 'mood': line.get('mood', 'all'),
                               'inference_timesteps': steps, 'cfg_value': guidance, 'max_steps': cap,
                               'backend_marker': required, 'seconds': duration}}
            take = records["takes"][line["id"]]
            take["qa"] = args.history.inspect(line["say"], dest.resolve(), take["sha256"])
            if take["qa"]["flags"]:
                print(f"REVIEW {line['id']}: {take['qa']}", flush=True)
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=provenance.parent,
                                             delete=False) as f:
                temp = Path(f.name)
                json.dump(records, f, ensure_ascii=False, indent=1)
            os.replace(temp, provenance)
            print(f"{line['id']}: {duration:.2f}s", flush=True)


def prepare_reference(reference, tmp, sf):
    """Prepare the 16 kHz PCM16 reference that the VoxCPM2 encoder reads."""
    info = sf.info(reference)
    rate = info.samplerate
    cli_reference = reference.resolve()
    if info.format != 'WAV' or info.subtype != 'PCM_16':
        data, _ = sf.read(reference, dtype='float64')
        cli_reference = tmp / 'reference_pcm16.wav'
        sf.write(cli_reference, data, rate, subtype='PCM_16')

    processing = {'converted_from': info.subtype, 'subtype': 'PCM_16',
                  'source_sample_rate': rate, 'sample_rate': REFERENCE_SAMPLE_RATE}
    if rate != REFERENCE_SAMPLE_RATE:
        import numpy as np
        from scipy.signal import resample_poly

        # The native encoder decimates 48 kHz inputs without a low-pass filter.
        # Resample the PCM16 signal here to prevent aliasing at the encoder input.
        data, _ = sf.read(cli_reference, dtype='float64')
        divisor = gcd(rate, REFERENCE_SAMPLE_RATE)
        up, down = REFERENCE_SAMPLE_RATE // divisor, rate // divisor
        window = ('kaiser', 8.6)
        data = resample_poly(data, up, down, window=window)
        processing['resampling'] = {'method': 'polyphase', 'up': up, 'down': down, 'window': list(window)}

        # A filtered peak can exceed the PCM16 range even if the source fit.
        peak = float(np.max(np.abs(data), initial=0.0))
        pcm16_max = 32767 / 32768
        if peak > pcm16_max:
            gain = pcm16_max / peak
            data *= gain
            processing['peak_gain'] = gain
        cli_reference = tmp / 'reference_16k.wav'
        sf.write(cli_reference, data, REFERENCE_SAMPLE_RATE, subtype='PCM_16')

    if cli_reference == reference.resolve():
        return cli_reference, None
    return cli_reference, {**processing, 'sha256': sha(cli_reference)}

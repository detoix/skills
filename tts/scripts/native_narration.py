"""VoxCPM2 native CLI adapter for narrate.py; settings stay in ignored runtime JSON."""
from contextlib import contextmanager, ExitStack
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


@contextmanager
def gufo_session(executable, model, reference, steps, guidance):
    """Use one local gufo-batch process for all lines of this script."""
    command = [executable, model, reference, str(steps), str(guidance)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding='utf-8') as process:
        def synthesize(line, wav):
            fields = (line['say'], line['direction'], str(line['seed']), str(wav))
            if any('\0' in field for field in fields):
                raise ValueError(f"Unexpected NUL in Gufo input for {line['id']}")
            try:
                process.stdin.write('\0'.join(fields) + '\0')
                process.stdin.flush()
                reply = process.stdout.readline()
            except BrokenPipeError as error:
                raise RuntimeError(f"Gufo exited during {line['id']}") from error
            marker, _, elapsed = reply.partition(' ')
            if marker != 'gufo-ok' or not elapsed.strip():
                raise RuntimeError(f"Gufo failed for {line['id']}: {reply.strip() or 'no reply'}")
            return float(elapsed)

        try:
            yield synthesize
        finally:
            process.stdin.close()
        if process.wait():
            raise RuntimeError(f'Gufo exited with code {process.returncode}')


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

    backend = cfg.get('backend', 'vulkan')
    executable = resource('executable')
    executable_hash = sha(executable)
    steps = int(cfg.get('timesteps', DEFAULT_INFERENCE_TIMESTEPS))
    guidance = float(cfg.get('cfg', DEFAULT_CFG_VALUE))
    if steps < 1 or not np.isfinite(guidance) or guidance <= 0:
        raise ValueError('Solver steps and CFG must be positive')
    if backend == 'gufo':
        model = resource('model')
        runtime = {'model': f'VoxCPM2 Gufo ({model.name})', 'model_sha256': {model.name: sha(model)},
                   'invocation': 'batch CLI', 'backend_marker': 'gufo-ok'}
    elif backend == 'vulkan':
        base, acoustic = resource('base_model'), resource('acoustic_model')
        cap = int(cfg.get('max_steps', 1000))
        if cap < 1:
            raise ValueError('Decode limit must be positive')
        required = cfg.get('backend_marker')
        options = ['--timesteps', str(steps), '--cfg', str(guidance), '--steps', str(cap)]
        models = [str(base), str(acoustic)]
        runtime = {'model': 'VoxCPM2 GGUF', 'model_sha256': {'base': sha(base), 'acoustic': sha(acoustic)},
                   'invocation': 'per-line CLI', 'backend_marker': required, 'max_steps': cap}
    else:
        raise ValueError(f'Unknown native narration backend: {backend}')
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    provenance = Path(args.provenance) if args.provenance else out / 'provenance.json'
    provenance.parent.mkdir(parents=True, exist_ok=True)
    records = json.loads(provenance.read_text()) if provenance.exists() else {'takes': {}}
    reference = voice.resolve()
    with tempfile.TemporaryDirectory(prefix='.native-', dir=out) as temp_dir, ExitStack() as stack:
        tmp = Path(temp_dir).resolve()
        cli_reference, converted = prepare_reference(reference, tmp, sf)
        ref_info = {'reference_file': str(reference), 'reference_sha256': sha(reference),
                    'reference_cli': converted}
        if backend == 'gufo':
            synthesize = stack.enter_context(gufo_session(executable, model, cli_reference, steps, guidance))
        for line in lines:
            filename = f"output_{index[line['id']]:03d}.wav"
            wav, dest = tmp / filename, out / filename
            timing = {}
            if backend == 'gufo':
                timing['synthesis_seconds'] = synthesize(line, wav)
            else:
                command = [str(executable), '-t', line['input'], '-r', str(cli_reference),
                           '--seed', str(line['seed']), '-o', str(wav), *options, *models]
                result = subprocess.run(command, capture_output=True, text=True)
                if result.returncode:
                    raise RuntimeError(f"Native synthesis failed for {line['id']}:\n{result.stderr[-4000:]}")
                if required and required not in result.stderr + result.stdout:
                    raise RuntimeError('Expected native backend was not confirmed')
            audio, rate = sf.read(wav, dtype='float32')
            if backend == 'gufo' and (rate != 48000 or audio.ndim != 1):
                raise ValueError(f"Expected mono 48 kHz Gufo output for {line['id']}")
            duration = len(audio) / rate
            if not len(audio) or not np.isfinite(audio).all() or not np.any(audio):
                raise ValueError(f"Native output for {line['id']} is empty, silent or nonfinite")
            # Each acoustic patch represents 0.16 seconds; a capped take needs review.
            if backend == 'vulkan' and duration >= (cap - 1) * 0.16:
                raise ValueError(f"Native output for {line['id']} reached the decode cap; increase max_steps")
            os.replace(wav, dest)
            records['takes'][line['id']] = {
                'file': os.path.relpath(dest), 'sha256': sha(dest), 'text': line['say'],
                'direction': line.get('direction'), 'source': 'narrate.py/native',
                'generation': {**runtime, **ref_info, **timing, 'backend': backend,
                               'engine_sha256': executable_hash, 'mode': 'controllable cloning',
                               'seed': line['seed'], 'control': line['direction'], 'mood': line.get('mood', 'all'),
                               'inference_timesteps': steps, 'cfg_value': guidance, 'seconds': duration}}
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

#!/usr/bin/env python3
"""Pronunciation QA for generated TTS chunks."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from pronunciation import base_language, compare_line, expected_text


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve_audio_path(tts_dir: Path, chunk: dict[str, Any], index: int) -> Path | None:
    candidates: list[Path] = []
    chunk_id = str(chunk.get("chunk_id") or chunk.get("id") or "").strip()
    if chunk_id:
        candidates.extend(
            [
                tts_dir / f"{chunk_id}.wav",
                tts_dir / f"{chunk_id.lower()}.wav",
                tts_dir / f"{chunk_id.upper()}.wav",
            ]
        )
    candidates.append(tts_dir / f"T{index + 1:02d}.wav")
    candidates.append(tts_dir / f"output_{index + 1:03d}.wav")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def import_asr_backend() -> tuple[str, Any]:
    try:
        import whisperx  # type: ignore

        return "whisperx", whisperx
    except Exception:
        pass
    try:
        import whisper  # type: ignore

        return "whisper", whisper
    except Exception as exc:
        raise RuntimeError("No ASR backend available. Run scripts/setup_runtime.sh --asr and use the skill's .venv interpreter.") from exc


def make_whisperx_transcriber(whisperx: Any, language: str, model_name: str, device: str, compute_type: str) -> Any:
    try:
        model = whisperx.load_model(model_name, device=device, compute_type=compute_type, language=language)
    except TypeError:
        model = whisperx.load_model(model_name, device=device, compute_type=compute_type)

    def transcribe(audio_path: Path) -> str:
        audio = whisperx.load_audio(str(audio_path))
        try:
            result = model.transcribe(audio, batch_size=8, language=language)
        except TypeError:
            result = model.transcribe(audio, batch_size=8)
        return " ".join(str(segment.get("text", "")).strip() for segment in result.get("segments", [])).strip()

    return transcribe


def make_whisper_transcriber(whisper: Any, language: str, model_name: str) -> Any:
    model = whisper.load_model(model_name)

    def transcribe(audio_path: Path) -> str:
        try:
            result = model.transcribe(str(audio_path), language=language)
        except TypeError:
            result = model.transcribe(str(audio_path))
        return str(result.get("text", "")).strip()

    return transcribe


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run ASR pronunciation QA on clean TTS chunks.")
    parser.add_argument("--project-dir", default=".", help="Project directory.")
    parser.add_argument("--script", help="Path to script.json. Defaults to <project-dir>/script.json.")
    parser.add_argument("--tts-dir", help="Directory with clean TTS chunks. Defaults to <project-dir>/tts/clean.")
    parser.add_argument("--language", help="ASR language code. Defaults to script metadata.language.")
    parser.add_argument("--output", help="Output report path. Defaults to <project-dir>/manifests/tts-pronunciation-qa.json.")
    parser.add_argument("--against", help="Previous takes directory for waveform comparisons")
    parser.add_argument("--model", default="small", help="ASR model name for WhisperX/whisper.")
    parser.add_argument("--device", default="cpu", help="WhisperX device.")
    parser.add_argument("--compute-type", default="int8", help="WhisperX compute type.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    project_dir = Path(args.project_dir).resolve()
    script_path = Path(args.script).resolve() if args.script else project_dir / "script.json"
    tts_dir = Path(args.tts_dir).resolve() if args.tts_dir else project_dir / "tts" / "clean"
    output_path = Path(args.output).resolve() if args.output else project_dir / "manifests" / "tts-pronunciation-qa.json"

    report: dict[str, Any] = {
        "script": str(script_path),
        "tts_dir": str(tts_dir),
        "output": str(output_path),
        "status": "error",
        "chunks": [],
        "errors": [],
    }

    try:
        script = load_json(script_path)
        chunks = script if isinstance(script, list) else script.get("tts_chunks") if isinstance(script, dict) else None
        if not isinstance(chunks, list) or not chunks:
            raise ValueError("script must be a non-empty narration list or contain a tts_chunks array")
        metadata = script.get("metadata", {}) if isinstance(script, dict) else {}
        language = base_language(args.language or str(metadata.get("language") or ""))
        if not language:
            raise ValueError("language is required via --language or metadata.language")

        backend_name, backend = import_asr_backend()
        if backend_name == "whisperx":
            transcribe = make_whisperx_transcriber(backend, language, args.model, args.device, args.compute_type)
        else:
            transcribe = make_whisper_transcriber(backend, language, args.model)
        report["language"] = language
        report["backend"] = backend_name
        report["policy"] = "Every unresolved word edit requires audio review; ASR is not proof of a pronunciation error."

        from take_qa import TakeHistory
        history = TakeHistory()
        any_failed = False
        for index, chunk in enumerate(chunks):
            if not isinstance(chunk, dict):
                report["errors"].append(f"tts_chunks[{index}] must be an object")
                any_failed = True
                continue
            chunk_id = str(chunk.get("chunk_id") or chunk.get("id") or f"T{index + 1:02d}")
            expected = expected_text(chunk)
            audio_path = resolve_audio_path(tts_dir, chunk, index)
            if not expected:
                report["errors"].append(f"{chunk_id}: missing check_text, voice_text or say")
                any_failed = True
                continue
            if audio_path is None:
                report["errors"].append(f"{chunk_id}: missing clean TTS wav")
                any_failed = True
                continue

            if args.against:
                old = resolve_audio_path(Path(args.against), chunk, index)
                if old:
                    history.add(expected, old, hashlib.sha256(old.read_bytes()).hexdigest())
            audio_qa = history.inspect(expected, audio_path, hashlib.sha256(audio_path.read_bytes()).hexdigest())
            actual = transcribe(audio_path)

            comparison = compare_line(chunk, actual, language)
            if not comparison["passed"] or audio_qa["flags"]:
                any_failed = True
            report["chunks"].append(
                {
                    "chunk_id": chunk_id,
                    "audio": str(audio_path),
                    "expected": expected,
                    "qa": audio_qa,
                    "asr_transcript": actual,
                    **comparison,
                }
            )

        report["status"] = "error" if report["errors"] else "review" if any_failed else "pass"
        write_json(output_path, report)
        if report["status"] != "pass":
            print(f"TTS pronunciation QA {report['status']}: {output_path}", file=sys.stderr)
            return 2 if report["errors"] else 1
        print(f"TTS pronunciation QA passed: {output_path}")
        return 0
    except Exception as exc:
        report["errors"].append(str(exc))
        report["status"] = "error"
        write_json(output_path, report)
        print(f"TTS pronunciation QA error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

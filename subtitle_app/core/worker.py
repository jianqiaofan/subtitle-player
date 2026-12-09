from __future__ import annotations

import tempfile
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

from core.audio import extract_audio
from core.config import AppConfig
from core.listening import PLAYABLE_AUDIO_SUFFIXES
from core.subtitle import write_subtitle_file
from core.transcriber import practice_audio_reference, transcribe, write_words_file


class TranscribeWorker(QThread):
    log = pyqtSignal(str)
    file_started = pyqtSignal(str)
    file_finished = pyqtSignal(str, str)
    file_failed = pyqtSignal(str, str)
    progress = pyqtSignal(int, int)
    all_done = pyqtSignal()

    def __init__(self, files: list[Path], config: AppConfig) -> None:
        super().__init__()
        self.files = files
        self.config = config
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def _emit_log(self, message: str) -> None:
        self.log.emit(message)

    def run(self) -> None:
        total = len(self.files)

        with tempfile.TemporaryDirectory(prefix="subtitle_app_") as tmp:
            work_dir = Path(tmp)

            try:
                from core.transcriber import get_whisper_model
                get_whisper_model(self.config, self._emit_log)
            except Exception as exc:
                self._emit_log(f"模型加载失败: {exc}")
                self.all_done.emit()
                return

            if self.config.wav2vec_align:
                try:
                    from core.forced_align import prepare_wav2vec_aligner

                    prepare_wav2vec_aligner(self._emit_log)
                except Exception as exc:
                    self._emit_log(f"wav2vec 对齐模型加载失败: {exc}")
                    self.all_done.emit()
                    return

            for index, media_path in enumerate(self.files, start=1):
                if self._cancelled:
                    self._emit_log("任务已取消。")
                    break

                self.progress.emit(index, total)
                self.file_started.emit(str(media_path))
                self._emit_log(f"\n===== 开始处理 ({index}/{total}): {media_path.name} =====")

                try:
                    self._emit_log("正在提取音频...")
                    audio_path = extract_audio(media_path, work_dir)
                    self._emit_log(
                        f"音频已提取: {audio_path.name} ({audio_path.stat().st_size / 1024:.0f} KB)"
                    )
                    segments, sentences = transcribe(audio_path, self.config, self._emit_log)
                    if self.config.wav2vec_align:
                        from core.forced_align import align_sentences

                        self._emit_log("正在用 wav2vec 强制对齐词时间...")
                        sentences = align_sentences(
                            audio_path,
                            sentences,
                            language=self.config.language,
                            on_log=self._emit_log,
                            is_cancelled=lambda: self._cancelled,
                        )

                    output_path = self.config.build_output_path(media_path)
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    write_subtitle_file(segments, output_path, self.config.output_format)
                    self._emit_log(f"已保存: {output_path}")

                    words_path = self.config.build_words_output_path(media_path)
                    audio_ref = practice_audio_reference(media_path, audio_path, words_path)
                    write_words_file(words_path, media_path.stem, audio_ref, sentences)
                    self._emit_log(f"已保存练习稿: {words_path}")
                    if media_path.suffix.lower() not in PLAYABLE_AUDIO_SUFFIXES:
                        self._emit_log(f"已复制可播放音频: {words_path.parent / audio_ref}")
                    self.file_finished.emit(str(media_path), str(output_path))
                except Exception as exc:
                    self._emit_log(f"失败: {exc}")
                    self.file_failed.emit(str(media_path), str(exc))

        self.all_done.emit()

"""用 Windows 语音合成一段约 30 秒的例句，并记下每个词的时间。

只在本机生成 examples/listening 里的测试音频，精听窗口不会调用它。
"""

from __future__ import annotations

import json
import subprocess
import wave
from pathlib import Path

SENTENCES = [
    ("Great Land hotel. How can I help you?", "大地酒店。请问需要什么帮助？"),
    ("Hello. Do you have any vacancies?", "你好。请问你们有空房吗？"),
    ("Yes, we still have a double room this week.", "有的，这周我们还有一间双人房。"),
    ("How much do you charge for one double room?", "一间双人房要多少钱？"),
    ("It is sixty nine pounds per night.", "每晚六十九英镑。"),
    ("How long will you be staying?", "你们要住多久呢？"),
    ("I will stay for two nights.", "我想住两个晚上。"),
    ("That sounds fair. I will take the room.", "听起来可以。我订这间房。"),
]

_GAP_SEC = 0.45
_POWERSHELL = r"""
Add-Type -AssemblyName System.Speech
Add-Type -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Speech.Synthesis;
using System.Text;
public static class ListeningSample {
  public static void Build(string linesPath, string outDir) {
    int index = 0;
    using (var synth = new SpeechSynthesizer()) {
      synth.SelectVoice("Microsoft Zira Desktop");
      synth.Rate = -2;
      foreach (var raw in File.ReadAllLines(linesPath)) {
        var line = raw.Trim();
        if (line.Length == 0) continue;
        index++;
        var marks = new List<string>();
        EventHandler<SpeakProgressEventArgs> handler = (s, e) => {
          marks.Add(e.Text + "\t" + e.AudioPosition.TotalSeconds.ToString(CultureInfo.InvariantCulture));
        };
        synth.SpeakProgress += handler;
        synth.SetOutputToWaveFile(Path.Combine(outDir, "part" + index + ".wav"));
        synth.Speak(line);
        synth.SetOutputToNull();
        synth.SpeakProgress -= handler;
        File.WriteAllLines(Path.Combine(outDir, "part" + index + ".txt"), marks, new UTF8Encoding(false));
      }
    }
  }
}
"@ -ReferencedAssemblies System.Speech -Language CSharp
[ListeningSample]::Build($env:LISTENING_LINES, $env:LISTENING_OUT)
"""


def main() -> None:
    folder = Path(__file__).resolve().parent
    work = folder / "_parts"
    work.mkdir(parents=True, exist_ok=True)
    lines = work / "lines.txt"
    lines.write_text("\n".join(text for text, _translation in SENTENCES) + "\n", encoding="utf-8")
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", _POWERSHELL],
        check=True,
        env={
            **dict(**{key: value for key, value in __import__("os").environ.items()}),
            "LISTENING_LINES": str(lines),
            "LISTENING_OUT": str(work),
        },
    )

    pieces: list[tuple[list[int], int, int, int]] = []
    for index in range(1, len(SENTENCES) + 1):
        wav_path = work / f"part{index}.wav"
        with wave.open(str(wav_path), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            frames = handle.readframes(handle.getnframes())
        samples = list(frames)
        pieces.append((samples, channels, width, rate))

    channels, width, rate = pieces[0][1], pieces[0][2], pieces[0][3]
    frame_bytes = channels * width
    gap = b"\x00" * int(rate * _GAP_SEC) * frame_bytes
    audio = bytearray()
    segments = []
    cursor = 0.0
    for index, ((text, translation), (samples, *_rest)) in enumerate(zip(SENTENCES, pieces), start=1):
        marks = _read_marks(work / f"part{index}.txt")
        spoken = (len(samples) / frame_bytes) / rate
        last_mark = marks[-1][1] if marks else 0.0
        duration = max(spoken, last_mark + 0.28)
        pad_frames = int(round((duration - spoken) * rate))
        if pad_frames > 0:
            samples = samples + [0] * (pad_frames * frame_bytes)
        words = _align_words(text, marks, cursor, cursor + duration)
        segments.append(
            {
                "start": round(cursor, 3),
                "end": round(cursor + duration, 3),
                "text": text,
                "translation": translation,
                "words": words,
            }
        )
        audio.extend(samples)
        cursor += duration
        if index != len(SENTENCES):
            audio.extend(gap)
            cursor += _GAP_SEC

    wav_path = folder / "accommodation.wav"
    with wave.open(str(wav_path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        handle.writeframes(bytes(audio))
    payload = {"title": "Accommodation enquiry", "audio": wav_path.name, "segments": segments}
    script_path = folder / "accommodation.words.json"
    script_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {wav_path} ({cursor:.1f}s) and {script_path}")
    import shutil

    shutil.rmtree(work, ignore_errors=True)


def _read_marks(path: Path) -> list[tuple[str, float]]:
    marks: list[tuple[str, float]] = []
    if not path.is_file():
        return marks
    for line in path.read_text(encoding="utf-8").splitlines():
        if "\t" not in line:
            continue
        word, start = line.split("\t", 1)
        marks.append((word.strip(), float(start)))
    return marks


def _align_words(text: str, marks: list[tuple[str, float]], start: float, end: float) -> list[dict]:
    tokens = text.split()
    times: list[float] = []
    mark_index = 0
    for token in tokens:
        if mark_index < len(marks) and _norm(marks[mark_index][0]) == _norm(token):
            times.append(start + marks[mark_index][1])
            mark_index += 1
        elif mark_index < len(marks):
            times.append(start + marks[mark_index][1])
            mark_index += 1
        else:
            times.append(start)
    words = []
    for index, token in enumerate(tokens):
        word_start = min(max(start, times[index]), max(start, end - 0.08))
        word_end = times[index + 1] if index + 1 < len(times) else end
        word_end = min(max(word_start, word_end), end)
        words.append({"text": token, "start": round(word_start, 3), "end": round(word_end, 3)})
    if words:
        words[-1]["end"] = round(end, 3)
    return words


def _norm(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum() or ch == "'")


if __name__ == "__main__":
    main()

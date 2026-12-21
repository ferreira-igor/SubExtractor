# Changelog

## 1.0.0

- Fixed VobSub OCR language handling: regional codes such as `pt-BR` and `pt-PT` are reduced to the base code expected in the IDX header (`pt`).
- Fixed generated SRT path detection: the output path is now obtained through `subtitle.output_path(SrtWriter)`, as provided by pgsrip 0.4.0, instead of searching for files by filename pattern.
- Improved log formatting with timestamps, log levels, per-video/per-track grouping, aligned details, and a final summary.
- Full track inventory and detailed OCR messages are available with `--log-level DEBUG`.
- Updated automated tests for the log format and pgsrip output path.

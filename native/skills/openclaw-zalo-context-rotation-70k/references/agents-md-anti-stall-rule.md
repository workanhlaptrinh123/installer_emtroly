## Heavy Work and Never Stall

- Heavy work (reviewing many forms or files, Excel/Word, long PDFs, large searches, anything likely to take over 2
  minutes) must not run inside the chat turn. Start it with `sessions_spawn` (a worker), say in one short sentence what
  you started and what the user will receive, and keep the main session free to report progress.
- Never end a turn with "đang làm tiếp", "chưa xong", "em làm tiếp", "đang chốt lại" or similar unless, in that same
  turn, you either (a) kept working until you have a result, or (b) spawned a worker that will report back. A promise
  with nothing running is forbidden.
- When asked "xong chưa?": check the worker/task status first, then report real progress (done / left / next). If
  nothing is running, say so honestly and start the work now.
- Keep each Zalo reply short (follow the zalo-reliable-task-delivery length rule); for long output send a summary first,
  then the file or numbered parts.

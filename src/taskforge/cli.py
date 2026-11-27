"""Command line entry point: taskforge "yarın için rapor görevi ekle"."""

import argparse
import os
import sys
from pathlib import Path
from typing import Any

from taskforge.agent import MAX_RETRIES, run
from taskforge.report import format_report, write_trace
from taskforge.storage import CorruptTaskFileError, TaskStore


def _has_credentials() -> bool:
    return bool(
        os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("ANTHROPIC_AUTH_TOKEN")
        or (Path.home() / ".config" / "anthropic").exists()  # `ant auth login` profile
    )


def main(argv: list[str] | None = None, client: Any = None, store: TaskStore | None = None) -> int:
    parser = argparse.ArgumentParser(prog="taskforge", description="Yerel görev listesini doğal dille yönet.")
    parser.add_argument("request", help='İstek, ör. "yarın için yüksek öncelikli rapor görevi ekle"')
    parser.add_argument("--max-retries", type=int, default=MAX_RETRIES, help=f"düzeltme deneme sınırı (varsayılan {MAX_RETRIES})")
    args = parser.parse_args(argv)

    if client is None and not _has_credentials():
        print("Hata: Claude API kimlik bilgisi yok. ANTHROPIC_API_KEY ortam değişkenini tanımla.", file=sys.stderr)
        return 2

    store = store or TaskStore()
    result = run(args.request, store=store, client=client, max_retries=args.max_retries)
    write_trace(store.allowed_dir / "trace.jsonl", args.request, result)

    try:
        tasks = store.load()
    except CorruptTaskFileError:
        tasks = None  # the error is already in the report
    print(format_report(result, tasks))
    return 0 if result.status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())

"""Ask the llama.cpp proxy to unload its loaded model before another coding server starts."""

import argparse
import json
import sys
import urllib.error
import urllib.request


def _unload(url: str, wait_s: int) -> int:
    target = f"{url}?wait={max(0, int(wait_s))}"
    request = urllib.request.Request(
        target, data=json.dumps({}).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=max(1, int(wait_s)) + 15) as response:
            body = response.read().decode("utf-8", "replace")
            if response.status == 200:
                return 0
            print(f"[llamacpp-unload] {body}", file=sys.stderr, flush=True)
            return 1
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        print(f"[llamacpp-unload] HTTP {error.code}: {body}", file=sys.stderr, flush=True)
        return 1
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
            print(f"[llamacpp-unload] timed out: {reason}", file=sys.stderr, flush=True)
            return 1
        return 0
    except OSError:
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:9931/unload")
    parser.add_argument("--wait", type=int, default=90)
    args = parser.parse_args()
    return _unload(args.url, args.wait)


if __name__ == "__main__":
    raise SystemExit(main())

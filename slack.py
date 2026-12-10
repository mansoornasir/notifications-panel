"""Messages to Slack (docs/pi-setup.md, "Slack messages"). After pull-update.sh has installed a version from
GitHub, or put the previous one back, it calls deploy() through the version now running. The server's slack_loop
posts the emergency alert and events going on or off, and a weekly report. The address is a Slack incoming webhook
in SLACK_URL_FILE: no file, no message. The board's own messages go to SLACK_BOARD_URL_FILE when it exists (its
own channel)."""
import json
import sys
import urllib.request

import config

HOOKS = "https://hooks.slack.com/"  # the only place the address may point to (the tests change it)


def escape(text):
    # Slack reads <...> as links and mentions: a commit subject with <!channel> must not ping everyone.
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def url_file(board=False):
    """The file with the webhook address. board: the emergency messages and weekly report, which may have a channel
    of their own."""
    return config.SLACK_BOARD_URL_FILE if board and config.SLACK_BOARD_URL_FILE.is_file() else config.SLACK_URL_FILE


def post(text, board=False):
    """Sends text to the channel of the webhook. False when Slack messages are off (no address file)."""
    f = url_file(board)
    try:
        url = f.read_text().strip()
    except OSError:
        return False
    if not url.startswith(HOOKS):  # the message would go to whoever the address names
        raise ValueError(f"{f.name} does not hold a Slack webhook address")
    req = urllib.request.Request(url, data=json.dumps({"text": escape(text)}).encode(),
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=30).close()
    return True


def deploy(result, about):
    """result and about as pull-update.sh writes them to the Activity log. Never raises: the update is done."""
    mark = ":white_check_mark:" if result == "installed a new version" else ":x:"
    try:
        post(f"{mark} Notice board {result}: {about}")
    except Exception as e:
        failed(e)


def failed(e):
    # Never the address in the log: anyone who has it can post to the channel.
    print("Slack message not sent:", type(e).__name__, getattr(e, "reason", "") or getattr(e, "code", ""),
          file=sys.stderr, flush=True)

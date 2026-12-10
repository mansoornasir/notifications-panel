"""Deploy messages to Slack (docs/pi-setup.md, "Slack deploy messages"). After pull-update.sh has installed a
version from GitHub, or put the previous one back, it calls deploy() through the version now running. The address
is a Slack incoming webhook in SLACK_URL_FILE: no file, no message."""
import json
import sys
import urllib.request

import config

HOOKS = "https://hooks.slack.com/"  # the only place the address may point to (the tests change it)


def escape(text):
    # Slack reads <...> as links and mentions: a commit subject with <!channel> must not ping everyone.
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def post(text):
    """Sends text to the channel of the webhook. False when Slack messages are off (no SLACK_URL_FILE)."""
    try:
        url = config.SLACK_URL_FILE.read_text().strip()
    except OSError:
        return False
    if not url.startswith(HOOKS):  # the message would go to whoever the address names
        raise ValueError(f"{config.SLACK_URL_FILE.name} does not hold a Slack webhook address")
    req = urllib.request.Request(url, data=json.dumps({"text": escape(text)}).encode(),
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=30).close()
    return True


def deploy(result, about):
    """result and about as pull-update.sh writes them to the Activity log. Never raises: the update is done."""
    mark = ":white_check_mark:" if result == "installed a new version" else ":x:"
    try:
        post(f"{mark} Notice board {result}: {about}")
    except Exception as e:  # never the address in the log: anyone who has it can post to the channel
        print("Slack message not sent:", type(e).__name__, getattr(e, "reason", "") or getattr(e, "code", ""),
              file=sys.stderr, flush=True)

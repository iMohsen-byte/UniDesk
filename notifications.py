
import os
import logging
import requests

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def send_telegram_notification(message):

    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        logger.warning("Telegram is not configured.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"

    payload = {
        "chat_id": chat_id,
        "text": message
    }

    try:
        response = requests.post(
            url,
            json=payload,
            timeout=10
        )

        return response.ok and response.json().get("ok", False)

    except (requests.RequestException, ValueError):
        logger.warning("Telegram notification failed.")
        return False


if __name__ == "__main__":
    success = send_telegram_notification(
        "UniDesk is successfully connected to Telegram!"
    )

    if success:
        print("Notification sent successfully.")
    else:
        print("Notification failed. Check your configuration.")

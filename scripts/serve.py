"""Cross-platform production entry point: python -m scripts.serve."""
import logging
import os
from dotenv import load_dotenv
import uvicorn


def main():
    load_dotenv()
    os.environ["APP_ENV"] = "production"
    os.environ.setdefault("SCHEDULER_ENABLED", "1")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")),
                workers=1, reload=False, proxy_headers=True,
                forwarded_allow_ips=os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1"),
                timeout_keep_alive=5, limit_concurrency=100)


if __name__ == "__main__":
    main()

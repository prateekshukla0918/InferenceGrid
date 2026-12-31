import uvicorn
from inferencegrid.config import load_settings

from .factory import create_app

settings = load_settings()
app = create_app(settings)

if __name__ == "__main__":
    uvicorn.run(
        app,
        host=settings.bind_host,
        port=settings.port,
        access_log=False,
        proxy_headers=False,
        ws_max_size=4096,
        ws_max_queue=2,
        ws_per_message_deflate=False,
    )

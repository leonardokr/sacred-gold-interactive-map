"""Ponto de entrada do mapa interativo do Sacred Gold."""

import sys
import threading
import time
import webbrowser
from pathlib import Path

from server import HTTPServer, SacredMapHandler

PORT = 8080


def open_browser(url: str):
    """Aguarda a inicializacao do servidor e abre o navegador padrao."""
    time.sleep(1.0)
    webbrowser.open(url)


def main():
    """Inicia o servidor e lanca a interface web no navegador."""
    server_address = ("127.0.0.1", PORT)
    try:
        httpd = HTTPServer(server_address, SacredMapHandler)
    except OSError:
        print(f"Porta {PORT} ocupada, tentando porta 8081...")
        httpd = HTTPServer(("127.0.0.1", 8081), SacredMapHandler)

    url = f"http://127.0.0.1:{httpd.server_port}"
    print(f"Mapa Interativo do Sacred Gold iniciado em: {url}")
    print("Pressione Ctrl+C para encerrar o servidor.")

    t = threading.Thread(target=open_browser, args=(url,), daemon=True)
    t.start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
        httpd.server_close()


if __name__ == "__main__":
    main()


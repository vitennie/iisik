import logging
import signal
import sys
from app.bootstrap import Container
from app.config import load_settings
from app.clients.network import serve
from app.clients.rpc_contracts import CONTRACTS
from app.services.market_data.cache import MarketCache
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(name)s %(message)s')

def main():
    name = sys.argv[1]
    settings = load_settings()
    if name == 'seed':
        container = Container(settings)
        container.init_schemas(event_tables=True)
        if settings.seed_on_startup:
            container.seed()
        return
    container = Container(settings, network=True)
    cache = MarketCache(container.dbs[name]) if name == "market_data" else None
    server, _ = serve(name, container.services[name], service_token=settings.service_token, response_cache=cache)
    container.events.start(name, CONTRACTS[name].interface.service_name)
    signal.signal(signal.SIGTERM, lambda *_: server.stop(5))
    try:
        server.wait_for_termination()
    finally:
        server.stop(5).wait()
        container.events.close()

if __name__ == '__main__': main()

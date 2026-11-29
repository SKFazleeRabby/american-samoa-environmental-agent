"""Verify the running MCP registry, rather than only checking an open TCP port."""
import argparse
import asyncio
import hashlib
import json

from fastmcp import Client


REQUIRED_TOOLS = frozenset({
    'list_stations', 'list_variables', 'compare_station_rainfall',
    'get_data_availability', 'get_observation_sample', 'get_observation_samples',
    'search_documents', 'get_document_metadata', 'get_document_passage',
    'calculate_spi', 'calculate_area_drought',
})


def registry_status(tools):
    names = {tool.name for tool in tools}
    missing = REQUIRED_TOOLS - names
    if missing:
        raise RuntimeError('MCP server is missing required tools: ' + ', '.join(sorted(missing)))
    # Include descriptions and schemas to support host/container parity checks.
    contracts = sorted((tool.model_dump(mode='json') for tool in tools), key=lambda item: item['name'])
    digest = hashlib.sha256(json.dumps(contracts, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return {'status': 'ok', 'tool_count': len(names), 'schema_sha256': digest}


async def check(url):
    async with asyncio.timeout(10):
        async with Client(url) as client:
            return registry_status(await client.list_tools())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8001/mcp')
    args = parser.parse_args(argv)
    print(json.dumps(asyncio.run(check(args.url))))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""Connection URL construction shared by the application and ingestion scripts."""
from sqlalchemy.engine import URL, make_url


def connection_url(explicit='', *, host='localhost', port=5432, name='drought', user='drought', password=''):
    if explicit:
        return make_url(explicit)
    if not password:
        raise ValueError('Set db_password or DATABASE_URL in .env')
    return URL.create('postgresql', username=user, password=password,
                      host=host, port=int(port), database=name)

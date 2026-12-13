"""认证服务的数据库连接池和启动检查。"""
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from backend.setup_db import database_url


@contextmanager
def session_factory():
    url = make_url(database_url()).set(drivername="postgresql+psycopg")
    engine = create_engine(url, pool_pre_ping=True, pool_timeout=4,
                           connect_args={"connect_timeout": 4}, hide_parameters=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT id FROM auth.users LIMIT 0"))
        yield sessionmaker(engine)
    finally:
        engine.dispose()

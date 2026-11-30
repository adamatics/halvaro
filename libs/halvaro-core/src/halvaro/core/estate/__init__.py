"""The estate layer of the Halvaro libraries (ADR 0026): one client for the APIs and MCP servers of the estate, entity models as data, and a loader that reads
tables through a SQL (MCP) server into frames that keep the data contract. The domain functions of the libraries never import this package; importing it does no
I/O (the network is used only when a client method or a loader runs).

    from halvaro.core.estate import EstateClient, HeadersHelper, SqlLoader
    from halvaro.finance import model
    client = EstateClient(token=HeadersHelper("python3 ~/.kb-mcp/headers.py"))
    loader = SqlLoader(client, "halvaro-mcp-business", model.TABLES)
    gl = loader.load("finance", "gl_account")

In an app (async): AsyncEstateClient with ForwardedToken and HttpxTransport of the app's own client, and AsyncSqlLoader (see aio.py).
Who is calling (ADR 0027): halvaro.core.estate.auth (Verifier, Identity, Directory, token exchange), with the extra halvaro-core[auth]; not imported here.
"""
from .aio import AsyncEstateClient, AsyncTransport, HttpxTransport, ThreadTransport
from .client import DEFAULT_BASE, EstateClient, ForwardedToken, HeadersHelper, StaticToken, TokenProvider, Transport, UrllibTransport, check_base
from .model import Column, TableSpec, check, to_frame
from .protocol import ApiResult, EstateError, Request, Response, SignInNeeded
from .sql import PAGE_ROWS, ROW_BUDGET, AsyncSqlLoader, SqlLoader, literal

__all__ = [
    "AsyncEstateClient", "AsyncTransport", "HttpxTransport", "ThreadTransport",
    "DEFAULT_BASE", "EstateClient", "ForwardedToken", "HeadersHelper", "StaticToken", "TokenProvider", "Transport", "UrllibTransport", "check_base",
    "Column", "TableSpec", "check", "to_frame",
    "ApiResult", "EstateError", "Request", "Response", "SignInNeeded",
    "PAGE_ROWS", "ROW_BUDGET", "AsyncSqlLoader", "SqlLoader", "literal",
]

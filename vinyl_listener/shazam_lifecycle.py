from typing import Awaitable, Callable, Protocol, TypeVar


class AsyncClosable(Protocol):
    async def close(self) -> None:
        ...


ClientT = TypeVar("ClientT", bound=AsyncClosable)
ResultT = TypeVar("ResultT")


async def use_shazam_client(
    client_factory: Callable[[], ClientT],
    operation: Callable[[ClientT], Awaitable[ResultT]],
) -> ResultT:
    client = client_factory()
    try:
        return await operation(client)
    finally:
        await client.close()

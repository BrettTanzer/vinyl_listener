import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from shazam_lifecycle import use_shazam_client


class FakeShazamClient:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


class ShazamLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_client_is_closed_after_successful_operation(self):
        client = FakeShazamClient()

        async def recognize(received):
            self.assertIs(received, client)
            return "recognized"

        result = await use_shazam_client(lambda: client, recognize)

        self.assertEqual(result, "recognized")
        self.assertTrue(client.closed)

    async def test_client_is_closed_when_operation_fails(self):
        client = FakeShazamClient()

        async def recognize(_):
            raise RuntimeError("recognition failed")

        with self.assertRaisesRegex(RuntimeError, "recognition failed"):
            await use_shazam_client(lambda: client, recognize)

        self.assertTrue(client.closed)

    async def test_each_operation_gets_a_fresh_client(self):
        clients = []

        def create_client():
            client = FakeShazamClient()
            clients.append(client)
            return client

        async def recognize(_):
            return "recognized"

        await use_shazam_client(create_client, recognize)
        await use_shazam_client(create_client, recognize)

        self.assertEqual(len(clients), 2)
        self.assertIsNot(clients[0], clients[1])
        self.assertTrue(all(client.closed for client in clients))


if __name__ == "__main__":
    unittest.main()

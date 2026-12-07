"""Regressões do streaming do chat, sem depender de uma instância do Dify."""
import asyncio
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import main  # noqa: E402


class ChatStreamTest(unittest.IsolatedAsyncioTestCase):
    async def test_keepalive_antes_e_durante_espera_e_fecha_ao_cancelar(self):
        fechado = asyncio.Event()

        async def eventos():
            try:
                await asyncio.Event().wait()
                yield "resposta"
            finally:
                fechado.set()

        with patch.object(main, "_CHAT_KEEPALIVE_S", 0.01):
            stream = main._chat_com_keepalive(eventos())
            self.assertEqual(await anext(stream), ": ping\n\n")
            self.assertEqual(await anext(stream), ": ping\n\n")
            self.assertEqual(await anext(stream), ": ping\n\n")
            await stream.aclose()
        self.assertTrue(fechado.is_set())

    async def _chat(self, resposta_dify):
        with patch.object(main.dify, "stream_chat", resposta_dify), patch.object(main.db, "registrar_uso") as uso:
            resposta = await main.chat(main.ChatIn(pergunta="teste"),
                                       {"chave": "chave-teste", "id": 1, "nome": "Teste"},
                                       {"username": "usuario"})
            eventos = [json.loads(bloco[5:]) async for bloco in resposta.body_iterator if bloco.startswith("data:")]
            return eventos, uso.call_args.args

    async def test_queda_depois_do_fim_registra_sucesso(self):
        fechado = asyncio.Event()

        async def resposta(*args):
            try:
                yield {"event": "message", "answer": "Resposta"}
                yield {"event": "message_end", "id": "mensagem-teste"}
                raise httpx.RemoteProtocolError("teste")
            finally:
                fechado.set()

        eventos, uso = await self._chat(resposta)
        self.assertEqual([ev["t"] for ev in eventos], ["texto", "fim"])
        self.assertEqual(eventos[-1]["message_id"], "mensagem-teste")
        self.assertEqual(uso[3], "pergunta")
        self.assertTrue(fechado.is_set())

    async def test_resposta_parcial_e_falhas_sao_reportadas(self):
        for falha, mensagem in [
            (None, "O agente encerrou a conexão antes de concluir a resposta."),
            (httpx.ReadTimeout("teste"), "O agente demorou demais para responder."),
            (httpx.RemoteProtocolError("teste"), "A conexão com o agente foi interrompida."),
        ]:
            with self.subTest(falha=falha):
                async def resposta(*args):
                    yield {"event": "message", "answer": "Resposta parcial"}
                    if falha is not None:
                        raise falha

                eventos, uso = await self._chat(resposta)
                self.assertEqual(eventos, [{"t": "texto", "v": "Resposta parcial"}, {"t": "erro", "v": mensagem}])
                self.assertEqual(uso[3], "erro")


if __name__ == "__main__":
    unittest.main()

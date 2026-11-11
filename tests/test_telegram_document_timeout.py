import asyncio

import httpx
import pytest

from app.telegram import Telegram, DeliveryFailure


@pytest.mark.parametrize('lost_response', [False, True])
def test_document_upload_has_own_budget_and_never_repeats_uncertain_send(lost_response):
    calls=[]
    def respond(request):
        calls.append(request)
        if request.url.path.endswith('/sendDocument') and lost_response:
            raise httpx.ReadTimeout('synthetic lost response', request=request)
        return httpx.Response(200,json={'ok':True,'result':{'message_id':1,'chat':{'id':123}}})
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond),timeout=.01) as client:
            telegram=Telegram('synthetic-token',client)
            await telegram.send_text(123,'Progress')
            if lost_response:
                with pytest.raises(DeliveryFailure):await telegram.send_pdf(123,b'%PDF-synthetic',is_mock=False)
            else:
                await telegram.send_pdf(123,b'%PDF-synthetic',is_mock=False)
        assert len(calls)==2
        assert calls[0].extensions['timeout']['read']==.01
        assert calls[1].extensions['timeout']['read']==120
        assert calls[1].extensions['timeout']['connect']==10
    asyncio.run(scenario())

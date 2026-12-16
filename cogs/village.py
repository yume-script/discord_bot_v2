"""
/마을 — 마을(proxmox-village)의 캐릭터에게 말을 걸어 답을 받아 온다(얇은 중계).

디스코드에서 `/마을 캐릭터 질문` 을 치면, 봇은 마을 서버의 /api/ask 로 그대로 넘기고
(대화 모델·시스템 프롬프트·키는 마을 서버만 들고 있다), 받은 답을 그 캐릭터인 척 웹훅으로
돌려준다(권한이 없으면 봇이 그냥 답). 마을 화면에서는 '비서'가 그 캐릭터에게 다녀오는
연출이 함께 보인다. PROXMOX_VILLAGE_URL 이 비어 있으면 명령은 비활성 안내만 한다.
"""
from __future__ import annotations

import logging

import discord
from discord import Interaction, app_commands
from discord.ext import commands

from config import settings
from core import village_bridge

log = logging.getLogger("village")

WEBHOOK_NAME = "마을 중계"


async def _send_as_character(channel: discord.abc.Messageable, name: str, content: str) -> bool:
    """답을 그 캐릭터 이름/모양으로 웹훅을 통해 보낸다. 성공하면 True.
    DM·권한 없음·웹훅 실패 등은 False 로 돌려(호출부가 평범히 답하게)."""
    if not settings.VILLAGE_WEBHOOK:
        return False
    # 웹훅은 서버(길드) 텍스트 채널에서만 만들 수 있다.
    parent = getattr(channel, "parent", None)   # 스레드면 부모 채널에 웹훅
    base = parent if isinstance(parent, discord.TextChannel) else channel
    if not isinstance(base, discord.TextChannel):
        return False
    try:
        hooks = await base.webhooks()
        hook = discord.utils.get(hooks, name=WEBHOOK_NAME)
        if hook is None:
            hook = await base.create_webhook(name=WEBHOOK_NAME)
        thread = channel if isinstance(channel, discord.Thread) else discord.utils.MISSING
        await hook.send(content=content[:1900], username=(name or "마을")[:80],
                        thread=thread, allowed_mentions=discord.AllowedMentions.none())
        return True
    except discord.Forbidden:
        return False
    except Exception as e:
        log.warning("캐릭터 웹훅 전송 실패: %s", e)
        return False


class Village(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="마을", description="마을 캐릭터에게 물어봐요 (비서가 담당에게 다녀옵니다)")
    @app_commands.describe(캐릭터="물어볼 상대(예: 미디어서버, 북오아시스)", 질문="전할 질문")
    async def village_ask(self, interaction: Interaction, 캐릭터: str, 질문: str):
        if not village_bridge.enabled():
            await interaction.response.send_message(
                "⚠ 마을 서버가 설정되지 않았어요 (.env 의 PROXMOX_VILLAGE_URL).", ephemeral=True)
            return
        await interaction.response.defer()
        out = await village_bridge.ask(캐릭터, 질문)
        if not out.get("ok"):
            await interaction.followup.send("⚠ " + str(out.get("error") or "답하지 못했어요"))
            return
        name = str(out.get("to") or 캐릭터)
        reply = str(out.get("reply") or "(빈 응답)")
        # 먼저 '물어본 질문'을 남겨 맥락을 보이고, 답은 캐릭터인 척 웹훅으로.
        await interaction.followup.send(f"💬 **{name}** 에게: {질문}")
        sent = await _send_as_character(interaction.channel, name, reply)
        if not sent:
            await interaction.followup.send(f"**{name}**: {reply[:1900]}")


async def setup(bot: commands.Bot):
    await bot.add_cog(Village(bot))

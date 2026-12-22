import asyncio
import logging

import discord
from discord.ext import commands

from ai.discord_reader import set_bot_client
from ai.mcp_manager import init_mcp
from core import side_accounts
from config import settings
from core.concurrency import image_gen_pool

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("app")

INITIAL_COGS = [
    "cogs.image_gen",
    "cogs.attendance",
    "cogs.lookup",
    "cogs.games",
    "cogs.admin",
    "cogs.fun",
    "cogs.chat",
    "cogs.village",
]


class AesunBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        # SERVER MEMBERS INTENT는 코드에서 실제로 쓰는 곳이 없어서(멤버 목록 캐싱, on_member_join
        # 등을 안 씀) 뺐다 - MESSAGE_CONTENT INTENT만 있으면 된다. message.author.display_name은
        # 멤버 인텐트 없이도 메시지 이벤트에 기본 포함된다.
        # LLM 답변, /개미소리 입력, 카톡 닉네임처럼 외부에서 들어온 텍스트를 그대로 되돌려 보내는
        # 곳이 많아서, 그 안에 섞인 @everyone/@here/역할 멘션이 실제 전체 알림으로 터지지 않게
        # 봇 전역에서 막는다 (유저 멘션은 /그림 폴백 등에서 쓰므로 허용).
        allowed_mentions = discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=True)
        super().__init__(command_prefix="!", intents=intents, allowed_mentions=allowed_mentions)

    async def setup_hook(self) -> None:
        # 이 봇 인스턴스를 등록해둔다 - ai/discord_reader.py의 도구가 특정 채널을 온디맨드로
        # 읽을 때 이 인스턴스를 그대로 재사용한다(새 로그인 없이).
        set_bot_client(self)

        # MCP 서버는 부팅 시 1회만 연결 (mcp_servers.yaml 기반)
        tools = await init_mcp()
        log.info("MCP tools loaded: %s", [t.name for t in tools])

        image_gen_pool.start()
        from core import memtrim
        self._memtrim_task = asyncio.create_task(memtrim.loop())   # 10분마다 쓰고 난 메모리를 OS에 (스왑 줄이기)

        # 슬래시 명령어 실행 중 예외가 나면 기본 핸들러가 조용히 삼킬 수 있어서
        # 트리 전역 에러 핸들러를 직접 붙인다.
        self.tree.on_error = self._on_app_command_error

        for cog in INITIAL_COGS:
            await self.load_extension(cog)
            log.info("loaded cog: %s", cog)

        from core import village_server
        await village_server.start()   # 마을 '디스코드봇' 주민과의 대화 (VILLAGE_CHAT_TOKEN 이 있을 때만)

        # 슬래시 명령어 동기화는 실패해도(권한/스코프 문제 등) 봇 전체가 죽으면 안 된다.
        # setup_hook에서 예외가 나면 discord.py가 로그인 자체를 중단시켜서 재시작 크래시루프에
        # 빠지므로, 여기서만 예외를 잡고 경고 로그를 남긴 뒤 나머지 기동은 계속 진행한다.
        try:
            if settings.DISCORD_GUILD_ID:
                guild = discord.Object(id=settings.DISCORD_GUILD_ID)
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
                log.info(
                    "슬래시 명령어 동기화 완료: %d개 (guild=%s, 즉시 반영됨) - %s",
                    len(synced), settings.DISCORD_GUILD_ID, [c.name for c in synced],
                )
            else:
                synced = await self.tree.sync()
                log.warning(
                    "슬래시 명령어 동기화 완료: %d개 (글로벌 - 디스코드 클라이언트 반영까지 "
                    "최대 1시간 걸릴 수 있음. DISCORD_GUILD_ID를 설정하면 즉시 반영됨) - %s",
                    len(synced), [c.name for c in synced],
                )
        except discord.HTTPException:
            log.exception(
                "슬래시 명령어 동기화 실패 - 봇 초대 URL에 'applications.commands' 스코프가 "
                "포함됐는지, DISCORD_GUILD_ID가 실제 서버 ID와 일치하는지 확인할 것. "
                "명령어 동기화만 건너뛰고 나머지 기능은 정상 기동한다."
            )

    async def on_ready(self):
        log.info("logged in as %s", self.user)

    async def _on_app_command_error(self, interaction: discord.Interaction, error: Exception):
        log.exception(
            "슬래시 명령어 실행 중 예외 (command=%s, user=%s)",
            getattr(interaction.command, "name", None),
            interaction.user.id,
            exc_info=error,
        )
        msg = "명령어 처리 중 오류가 발생했어요."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            log.exception("에러 메시지 전송조차 실패")

    async def on_interaction(self, interaction: discord.Interaction):
        # 슬래시 명령어가 봇까지 도달했는지 자체를 확인하기 위한 진단 로그.
        # "명령어는 보이는데 아무 반응 없음"일 때, 여기가 찍히면 도달은 한 것이고
        # 안 찍히면 디스코드->봇 전달 단계(중복 인스턴스, 게이트웨이 세션 등) 문제다.
        log.info(
            "interaction 수신: type=%s, command=%s, channel=%s",
            interaction.type,
            getattr(interaction.command, "name", None),
            interaction.channel_id,
        )


async def main():
    bot = AesunBot()
    async with bot:
        # 보조 계정(애순이/소라)은 같은 이벤트 루프에서 따로 로그인한다 - 실패해도 아메하나는 그대로 뜬다
        await side_accounts.start_all()
        try:
            await bot.start(settings.DISCORD_BOT_TOKEN)
        finally:
            await side_accounts.close_all()


if __name__ == "__main__":
    asyncio.run(main())

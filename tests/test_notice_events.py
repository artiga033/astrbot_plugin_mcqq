import asyncio
import enum
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class _Logger:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class _Platform:
    def __init__(self, config=None, event_queue=None):
        self.config = config or {}
        self.event_queue = event_queue


class _MessageType(enum.Enum):
    GROUP_MESSAGE = "GroupMessage"
    PRIVATE_MESSAGE = "PrivateMessage"


class _MessageChain:
    def __init__(self):
        self.chain = []

    def message(self, text):
        self.chain.append(text)
        return self


class _PlatformMetadata:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class _StarTools:
    @staticmethod
    def get_data_dir(name):
        return Path("/tmp") / name


def _module(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    sys.modules[name] = module
    return module


def _install_astrbot_stubs():
    astrbot = _module("astrbot", logger=_Logger())
    astrbot.__path__ = []

    api = _module("astrbot.api")
    api.__path__ = []
    platform = _module(
        "astrbot.api.platform",
        Platform=_Platform,
        AstrBotMessage=type("AstrBotMessage", (), {}),
        MessageMember=type(
            "MessageMember",
            (),
            {"__init__": lambda self, **kwargs: self.__dict__.update(kwargs)},
        ),
        PlatformMetadata=_PlatformMetadata,
        MessageType=_MessageType,
    )
    api.platform = platform
    _module("astrbot.api.event", MessageChain=_MessageChain)
    _module(
        "astrbot.api.message_components",
        Plain=type(
            "Plain",
            (),
            {"__init__": lambda self, text="": setattr(self, "text", text)},
        ),
        Image=type("Image", (), {}),
    )

    core = _module("astrbot.core")
    core.__path__ = []
    core_platform = _module("astrbot.core.platform")
    core_platform.__path__ = []
    _module(
        "astrbot.core.platform.astr_message_event",
        MessageSesion=type("MessageSesion", (), {}),
    )
    _module(
        "astrbot.core.platform.register",
        register_platform_adapter=lambda *args, **kwargs: lambda cls: cls,
        platform_cls_map={},
        platform_registry=[],
    )
    core_star = _module("astrbot.core.star")
    core_star.__path__ = []
    _module("astrbot.core.star.star_tools", StarTools=_StarTools)
    core_message = _module("astrbot.core.message")
    core_message.__path__ = []
    _module(
        "astrbot.core.message.message_event_result",
        MessageChain=_MessageChain,
    )


_install_astrbot_stubs()


class _MinecraftMessageEvent:
    pass


_module(
    "core.events.minecraft_event",
    MinecraftMessageEvent=_MinecraftMessageEvent,
)


class _CommandFactory:
    @staticmethod
    def setup_command_registry(message_handler):
        return None


_module("core.commands.command_factory", CommandFactory=_CommandFactory)
_module(
    "core.managers.websocket_manager",
    WebSocketManager=type("WebSocketManager", (), {}),
)
_module(
    "core.managers.message_sender",
    MessageSender=type("MessageSender", (), {}),
)


from core.adapters.minecraft_adapter import MinecraftPlatformAdapter
from core.config.server_types import QueqiaoV2
from core.handlers.message_handler import MessageHandler
from core.utils.bot_filter import BotFilter


class _BindingManager:
    def __init__(self, bindings):
        self.bindings = bindings

    def get_bound_groups(self, server_name):
        return self.bindings.get(server_name, [])


class _PlatformManager:
    @staticmethod
    def get_insts():
        platform = types.SimpleNamespace(
            meta=lambda: types.SimpleNamespace(
                name="aiocqhttp",
                id="qq_adapter_1",
            )
        )
        return [platform]


class NoticeEventTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.adapter = MinecraftPlatformAdapter.__new__(MinecraftPlatformAdapter)
        self.adapter.adapter_id = "minecraft_server_1"
        self.adapter._server_name = "ConfiguredServer"
        self.adapter.queqiao_v2 = True
        self.adapter.router = None
        self.adapter.bot_filter = BotFilter(filter_enabled=True)
        self.adapter.message_handler = MessageHandler(
            server_name=self.adapter._server_name,
            qq_message_prefix="[MC]",
            enable_join_quit=True,
            bot_filter=self.adapter.bot_filter,
            sync_chat_mc_to_qq=True,
            qq_to_mc_prefix="[QQ]",
        )
        self.adapter.binding_manager = _BindingManager(
            {
                "Installation04": ["10001"],
                "ConfiguredServer": ["10001", "10002"],
            }
        )
        self.adapter.send_to_bound_groups = AsyncMock()

    async def _handle(self, data):
        await self.adapter.handle_mc_message(json.dumps(data))

    async def test_join_and_quit_use_queqiao_sub_type(self):
        for event_name, sub_type, expected in (
            ("PlayerJoinEvent", "player_join", "加入了游戏"),
            ("PlayerQuitEvent", "player_quit", "离开了游戏"),
        ):
            with self.subTest(event_name=event_name):
                self.adapter.send_to_bound_groups.reset_mock()
                await self._handle(
                    {
                        "player": {"nickname": "artiga033"},
                        "event_name": event_name,
                        "post_type": "notice",
                        "sub_type": sub_type,
                        "server_name": "Installation04",
                        "server_type": "forge",
                    }
                )

                self.adapter.send_to_bound_groups.assert_awaited_once()
                groups, message = self.adapter.send_to_bound_groups.await_args.args
                self.assertEqual(groups, ["10001", "10002"])
                self.assertIn(expected, message)
                self.assertIn("artiga033", message)

    async def test_death_uses_nested_queqiao_text(self):
        await self._handle(
            {
                "death": {
                    "key": "death.attack.genericKill",
                    "text": "artiga033 was killed",
                },
                "player": {"nickname": "artiga033"},
                "event_name": "PlayerDeathEvent",
                "post_type": "notice",
                "sub_type": "player_death",
                "server_name": "Installation04",
                "server_type": "forge",
            }
        )

        groups, message = self.adapter.send_to_bound_groups.await_args.args
        self.assertEqual(groups, ["10001", "10002"])
        self.assertEqual(message, "[MC] ☠️ artiga033 was killed")

    async def test_achievement_uses_translation_text(self):
        await self._handle(
            {
                "achievement": {
                    "key": "minecraft:story/mine_diamond",
                    "display": {
                        "title": {"text": "Diamonds!"},
                        "frame": "task",
                    },
                    "translation": {
                        "text": "artiga033 has made the advancement [Diamonds!]",
                    },
                },
                "player": {"nickname": "artiga033"},
                "event_name": "PlayerAchievementEvent",
                "post_type": "notice",
                "sub_type": "player_achievement",
                "server_name": "Installation04",
                "server_type": "forge",
            }
        )

        groups, message = self.adapter.send_to_bound_groups.await_args.args
        self.assertEqual(groups, ["10001", "10002"])
        self.assertEqual(
            message,
            "[MC] 🏆 artiga033 has made the advancement [Diamonds!]",
        )

    async def test_legacy_event_name_is_still_supported(self):
        handler = self.adapter.message_handler
        callback = AsyncMock()
        data = {
            "player": {"nickname": "legacy_player"},
            "event_name": "PlayerJoinEvent",
        }

        handled = await handler.handle_player_join_quit(
            data=data,
            event_name="PlayerJoinEvent",
            server_class=QueqiaoV2(),
            bound_groups=["10001"],
            send_to_groups_callback=callback,
        )

        self.assertTrue(handled)
        callback.assert_awaited_once()

    async def test_bot_notice_is_filtered(self):
        await self._handle(
            {
                "player": {"nickname": "bot_camera"},
                "event_name": "PlayerJoinEvent",
                "sub_type": "player_join",
                "server_name": "Installation04",
                "server_type": "forge",
            }
        )

        self.adapter.send_to_bound_groups.assert_not_awaited()

    async def test_bound_group_message_uses_astrbot_session(self):
        self.adapter.send_to_bound_groups = (
            MinecraftPlatformAdapter.send_to_bound_groups.__get__(self.adapter)
        )
        self.adapter.context = types.SimpleNamespace(
            platform_manager=_PlatformManager(),
            send_message=AsyncMock(return_value=True),
        )

        await self.adapter.send_to_bound_groups(["10001"], "[MC] test")

        self.adapter.context.send_message.assert_awaited_once()
        session, message_chain = self.adapter.context.send_message.await_args.args
        self.assertEqual(session, "qq_adapter_1:GroupMessage:10001")
        self.assertEqual(message_chain.chain, ["[MC] test"])


if __name__ == "__main__":
    unittest.main()

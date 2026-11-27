# src/plugins/bili_downloader/__init__.py
from nonebot import on_command
from nonebot.adapters.onebot.v11 import GroupMessageEvent, Message, MessageSegment
from nonebot.params import CommandArg, ArgPlainText
from nonebot.log import logger
import asyncio

from .downloader import (
    manager,
    DownloadTask,
    TaskStatus,
    fetch_info,
    perform_download,
    DOWNLOAD_DIR,
)

bili_dl = on_command("下载视频", priority=10, block=True)
bili_cancel = on_command("结束下载", priority=10, block=True)
bili_list = on_command("任务列表", priority=10, block=True)


def _is_bili_url(text: str) -> bool:
    text = text.strip()
    return "bilibili.com" in text or "b23.tv" in text


# ========== 1. 发起下载（用户确认流程） ==========
@bili_dl.handle()
async def handle_start(
    event: GroupMessageEvent,
    args: Message = CommandArg(),
):
    user_id = event.user_id

    # 一人最多一个活跃任务
    if manager.exists_active(user_id):
        existing = manager.get(user_id)
        if existing and existing.status == TaskStatus.PENDING:
            await bili_dl.finish("你还有一个待确认的下载任务，请先处理它（回复“确认”或“取消”）。")
        else:
            await bili_dl.finish("你已有一个正在进行的下载任务，请等待完成或先发送“结束下载”。")

    url = args.extract_plain_text().strip()
    if not url or not _is_bili_url(url):
        await bili_dl.finish("请提供有效的 B 站视频链接。\n用法：/下载视频 <链接>")

    # 先提取元数据
    await bili_dl.send("正在获取视频信息，请稍候…")
    info = await fetch_info(url)
    if info is None:
        await bili_dl.finish("无法获取该视频的信息，请检查链接是否有效，或稍后再试。")

    # 注册一个 PENDING 任务
    task = DownloadTask(user_id=user_id, url=url, **info)
    ok = await manager.register(task)
    if not ok:
        await bili_dl.finish("注册任务失败，你可能已有活跃任务。")

    # 展示信息，并通过 got 等待用户确认
    duration_str = f"{int(info['duration'] // 60)}分{int(info['duration'] % 60)}秒" if info.get("duration") else "未知"
    prompt = (
        f"📺 视频信息：\n"
        f"标题：{info['title']}\n"
        f"UP主：{info['uploader']}\n"
        f"时长：{duration_str}\n\n"
        f"回复「确认」开始下载，回复「取消」放弃任务。"
    )
    await bili_dl.send(prompt)


@bili_dl.got("confirm", prompt="请回复「确认」或「取消」")
async def handle_confirm(
    event: GroupMessageEvent,
    confirm: str = ArgPlainText("confirm"),
):
    user_id = event.user_id
    task = manager.get(user_id)

    if task is None or task.status != TaskStatus.PENDING:
        await bili_dl.finish("没有找到待确认的任务，可能已过期。")

    answer = confirm.strip()
    if answer in ("确认", "是", "yes", "y"):
        # 启动真正的下载任务
        asyncio_task = asyncio.create_task(perform_download(task))
        task.asyncio_task = asyncio_task

        await bili_dl.send(f"开始下载：{task.title}\n下载完成后会自动发送到群里。")

        # 等待下载结束（不阻塞事件循环，但本 matcher 会保持挂起直到完成或取消）
        try:
            await asyncio_task
        except asyncio.CancelledError:
            await bili_dl.finish("下载已取消。")
        except Exception:
            await bili_dl.finish(f"下载失败：{task.error or '未知错误'}")

        # 下载完成：发送视频文件
        if task.status == TaskStatus.COMPLETED and task.filepath and task.filepath.exists():
            try:
                await bili_dl.finish(MessageSegment.video(task.filepath))
            except Exception as e:
                logger.exception("发送视频失败，文件可能过大")
                await bili_dl.finish(
                    f"视频已下载到服务器，但发送失败（文件可能超出平台限制）。\n"
                    f"文件名：{task.filepath.name}"
                )
        elif task.status == TaskStatus.CANCELLED:
            await bili_dl.finish("下载已取消。")
        else:
            await bili_dl.finish(f"下载未成功：{task.error or '未知原因'}")

    elif answer in ("取消", "否", "no", "n"):
        await manager.remove(user_id)
        await bili_dl.finish("已取消该下载任务。")
    else:
        await bili_dl.reject("回复无法识别，请重新回复「确认」或「取消」。")


# ========== 2. 结束当前下载 ==========
@bili_cancel.handle()
async def handle_cancel(event: GroupMessageEvent):
    user_id = event.user_id
    task = manager.get(user_id)

    if task is None:
        await bili_cancel.finish("你当前没有下载任务。")

    if task.status == TaskStatus.DOWNLOADING:
        ok = await manager.cancel(user_id)
        if ok:
            await bili_cancel.finish(f"正在取消下载：{task.title}…")
        else:
            await bili_cancel.finish("取消失败，任务可能刚刚已经结束。")
    elif task.status == TaskStatus.PENDING:
        await manager.remove(user_id)
        await bili_cancel.finish("已取消待确认的任务。")
    else:
        # 已完成或失败的任务，直接移除记录
        await manager.remove(user_id)
        await bili_cancel.finish(f"任务已处于「{task.status.value}」状态，记录已清理。")


# ========== 3. 列出所有任务 ==========
@bili_list.handle()
async def handle_list(event: GroupMessageEvent):
    tasks = manager.list_all()
    if not tasks:
        await bili_list.finish("当前没有任何下载任务。")

    lines = ["📋 当前下载任务："]
    for t in tasks:
        status_map = {
            TaskStatus.PENDING: "⏳ 待确认",
            TaskStatus.DOWNLOADING: "⬇️ 下载中",
            TaskStatus.CANCELLED: "🚫 已取消",
            TaskStatus.COMPLETED: "✅ 已完成",
            TaskStatus.FAILED: "❌ 失败",
        }
        label = status_map.get(t.status, t.status.value)
        title = t.title[:20] + ("…" if len(t.title) > 20 else "")
        lines.append(f"- 用户 {t.user_id}｜{label}｜{title}")

    await bili_list.finish("\n".join(lines))
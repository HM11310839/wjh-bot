from nonebot.adapters import Message
from nonebot.params import CommandArg
from nonebot.adapters.onebot.v11 import MessageSegment
from nonebot import on_command
from pathlib import Path
import time,random,os

from . import get_avatars

sleep_time = (1000,3000)
avatar_folder = Path("avatars")
if not avatar_folder.is_absolute():
    avatar_folder = Path(__file__).resolve().parent / avatar_folder
avatar_folder.mkdir(parents=True, exist_ok=True)


qq_avatar = on_command(cmd="avatar",aliases={"头像","qq头像"},priority=9, block=True)

def reply_func(func):
    def wrapper(*args, **kwargs):
        try:
            time.sleep(random.randint(*sleep_time)/1000)
            return func(*args, **kwargs)
        except Exception as e:
            print(f"{func.__name__} Have an error: {e}")
            return None
    return wrapper

@reply_func
@qq_avatar.handle()
async def handle_qq_avatar(args: Message = CommandArg()):
    qq_number = args.extract_plain_text().strip()
    if qq_number.isdigit():
        qq_number = int(qq_number)
        path = os.path.join(avatar_folder, f"{qq_number}.png")
        if os.path.exists(path):
            await qq_avatar.send(f"{qq_number}:\n"+MessageSegment.image(path))
        else:
            try:
                result = get_avatars.get_qq_avatar(qq_number,avatar_folder)
                if result:
                    if os.path.exists(path):
                        await qq_avatar.send(f"{qq_number}:\n"+MessageSegment.image(path))
                    else:
                        await qq_avatar.send("下载图片失败..")
                else:
                    await qq_avatar.send("下载图片失败...")
            except Exception as e:
                await qq_avatar.send("操作失败: " + str(e))
    else:
        await qq_avatar.send("输入参数有误 @... /avatar <qqnumber>")
    await qq_avatar.finish()
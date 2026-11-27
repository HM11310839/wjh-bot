import requests
import os

def get_qq_avatar(qq_number, save_path="avatars", size=640):
    print("qq_number", qq_number)
    if size not in [1,2,3,4,5,100,640]:
        return False

    if not os.path.exists(save_path):
        return False

    url = f"https://q.qlogo.cn/headimg_dl?dst_uin={qq_number}&spec={size}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    resp = requests.get(url, headers=headers, timeout=10)
    if resp.status_code == 200 and resp.headers["Content-Type"].startswith("image/"):
        path = os.path.join(save_path, f"{qq_number}.png")
        with open(path, "wb") as f:
            f.write(resp.content)
        return True
    else:
        return False

if __name__ == '__main__':
    print(get_qq_avatar(3788551441))
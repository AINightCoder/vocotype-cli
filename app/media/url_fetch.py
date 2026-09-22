"""URL 检测与下载：把视频网站链接下成本地完整媒体文件，供 transcribe 复用。

冻结成单 exe 后没有独立 yt-dlp.exe，所以这里以库方式 import yt_dlp 调用；
合并分流的音视频需要 ffmpeg，统一指向 vocotype 已打包的 imageio-ffmpeg 二进制，
确保干净机器（无系统 ffmpeg）上也能自包含运行。
"""
from __future__ import annotations

import logging
import re
from pathlib import Path


logger = logging.getLogger(__name__)

# 简单判断：http(s):// 开头即视为 URL，具体支不支持交给 yt-dlp 决定
_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def is_url(s: str) -> bool:
    """是否是 http(s) 链接（据此决定走下载分支还是本地文件分支）。"""
    return bool(_URL_RE.match(s.strip()))


def download_url(url: str, out_dir: Path) -> Path:
    """用 yt-dlp 把单个视频下到 out_dir，返回下载后的本地文件路径。

    - noplaylist：playlist 链接只下 URL 指向的那个视频
    - restrictfilenames：标题清洗成文件系统安全 slug
    - ffmpeg_location：指向 imageio-ffmpeg 自带二进制，合并分流音视频且零系统依赖
    - 代理：yt-dlp 默认读 HTTP_PROXY/HTTPS_PROXY 环境变量

    Raises:
        RuntimeError: 下载/解析失败（含不支持的站点、网络错误）。
    """
    import imageio_ffmpeg
    import yt_dlp

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    opts = {
        "noplaylist": True,
        "restrictfilenames": True,
        "outtmpl": str(out_dir / "%(title).80s.%(ext)s"),
        "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }

    logger.info("yt-dlp 下载: %s", url)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            # 合并/后处理后的最终文件路径在 requested_downloads[].filepath；
            # 取不到再退回 prepare_filename（趁 ydl 仍在上下文内）
            reqs = (info or {}).get("requested_downloads")
            if reqs and reqs[0].get("filepath"):
                final = Path(reqs[0]["filepath"])
            else:
                final = Path(ydl.prepare_filename(info))
    except Exception as exc:  # 主要是 yt_dlp.utils.DownloadError
        raise RuntimeError(f"yt-dlp 下载失败: {exc}") from exc

    if not final.exists():
        raise RuntimeError(f"下载完成但未定位到输出文件（url={url}）")
    logger.info("下载完成: %s", final)
    return final

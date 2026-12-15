# yt-dlp setup

### Setup onetime
```bash
python3 -m venv ~/.venvs/ytdlp
~/.venvs/ytdlp/bin/pip install -U "yt-dlp[default]"
sudo ln -sf ~/.venvs/ytdlp/bin/yt-dlp /usr/local/bin/yt-dlp
```

### Update yt-dlp
```bash
~/.venvs/ytdlp/bin/pip install -U "yt-dlp[default]"
```

### Restart service

```bash
systemctl --user daemon-reload
systemctl --user restart nats-download-service
```
FROM python:3.13-slim

WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 fonts-noto-cjk \
    && pip install --no-cache-dir 'playwright>=1.50.0' \
    && playwright install --with-deps chromium-headless-shell \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -u 10002 -m sandbox

COPY html_sandbox_executor /srv/html_sandbox_executor

ENV PLAYWRIGHT_BROWSERS_PATH=/root/.cache/ms-playwright
RUN cp -a /root/.cache/ms-playwright /home/sandbox/.cache-playwright \
    && mkdir -p /run/html-sandbox \
    && chown -R 10002:10002 /home/sandbox/.cache-playwright /srv /run/html-sandbox
ENV PLAYWRIGHT_BROWSERS_PATH=/home/sandbox/.cache-playwright

USER 10002:10002
CMD ["python", "-m", "html_sandbox_executor.server"]

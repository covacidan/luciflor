FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY luciflor ./luciflor
# The app runs as an unprivileged user: make the code readable regardless of host file permissions.
RUN chmod -R a+rX /srv/luciflor

RUN useradd --system --uid 10001 luciflor
USER luciflor

EXPOSE 8211
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8211/health', timeout=4).status == 200 else 1)"

# --proxy-headers so X-Forwarded-* from a reverse proxy are honoured.
CMD ["uvicorn", "luciflor.main:app", "--host", "0.0.0.0", "--port", "8211", "--proxy-headers", "--forwarded-allow-ips", "*"]

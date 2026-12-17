FROM python:3.12-slim
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libreoffice-calc fonts-liberation >/dev/null && rm -rf /var/lib/apt/lists/*
ENTRYPOINT ["libreoffice","--headless","-env:UserInstallation=file:///tmp/AURIS-demo-profile"]

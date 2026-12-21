FROM python:3.10-slim

# 国内构建加速：apt 换华为源（NAS 实测 28MB/s，官方源仅 ~300B/s）
RUN sed -i "s|deb.debian.org|mirrors.huaweicloud.com|g; s|security.debian.org|mirrors.huaweicloud.com|g" /etc/apt/sources.list.d/debian.sources

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RQALPHA_BUNDLE_PATH=/data/rqalpha/bundle

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        cron \
        curl \
        git \
        build-essential \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt
# 国内构建加速：pip 换中科大源（NAS 实测比官方源快 ~5 倍）
ENV PIP_INDEX_URL=https://mirrors.ustc.edu.cn/pypi/web/simple
RUN pip install --upgrade pip \
    && pip install --no-cache-dir -r /app/requirements.txt

# Install vnpy 4.3.0 from source
RUN pip install --no-cache-dir \
        "vnpy @ https://github.com/vnpy/vnpy/archive/refs/tags/4.3.0.tar.gz" \
    && pip install --no-cache-dir \
        vnpy_ctastrategy vnpy_ctabacktester vnpy_datamanager \
        vnpy_sqlite vnpy_rqdata vnpy_tushare vnpy_mysql \
        mplfinance \
    && pip install --no-cache-dir numpy==1.26.4

# Install vnpy_ctp from source
RUN pip install --no-cache-dir \
        "vnpy_ctp @ git+https://github.com/vnpy/vnpy_ctp.git" \
    && pip install --no-cache-dir numpy==1.26.4

ENV RQALPHA_IMAGE_BUNDLE_PATH=/opt/rqalpha/bundle
RUN mkdir -p /opt/rqalpha/bundle

COPY . /app
RUN mkdir -p /app/.gunicorn \
    && install -Dm644 /app/jupyter/overrides.json /usr/local/share/jupyter/lab/settings/overrides.json \
    && chmod +x /app/docker-entrypoint.sh

EXPOSE 54321
ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["gunicorn", "-c", "gunicorn.docker.py", "wsgi:app"]

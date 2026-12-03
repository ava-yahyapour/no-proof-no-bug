FROM python:3.8.1-slim
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
RUN if grep -qE 'stretch|buster' /etc/apt/sources.list 2>/dev/null; then \
      sed -i \
        -e 's|deb.debian.org/debian|archive.debian.org/debian|g' \
        -e 's|security.debian.org/debian-security|archive.debian.org/debian-security|g' \
        -e '/-updates/d' /etc/apt/sources.list; \
    fi \
    && apt-get -o Acquire::Check-Valid-Until=false update \
    && apt-get install -y --allow-unauthenticated --no-install-recommends build-essential git libffi-dev libssl-dev \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --upgrade 'pip<24.1' 'setuptools<69' wheel \
    && python -m pip install -r /tmp/requirements.txt \
    && python -m pip install 'coverage<7.3' 'pytest-timeout==1.4.2'
WORKDIR /work

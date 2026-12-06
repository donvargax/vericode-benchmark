# Arm image: Python 3.12, pinned hypothesis and pytest, and the opencode binary.
# The runner never pulls; build it once, locally. The build context must hold
# a copy of the host binary named `opencode` (opencode v2.2.1):
#
#   ctx=$(mktemp -d) && cp /usr/bin/opencode "$ctx/opencode"
#   docker build -t tessera-arm:pbt -f docker/arm/Dockerfile "$ctx"
FROM python:3.12-slim
RUN pip install --no-cache-dir hypothesis==6.170.12 pytest==9.2.0
COPY opencode /usr/local/bin/opencode
RUN chmod 0755 /usr/local/bin/opencode

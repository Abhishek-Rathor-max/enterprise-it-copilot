FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_ENV=production
WORKDIR /srv/copilot
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt && python -m pip check
COPY app/ ./app/
COPY static/ ./static/
COPY templates/index.html ./templates/index.html
COPY data/sample_kb/company_it_handbook.md data/sample_kb/service_desk_runbook.md ./data/sample_kb/
COPY data/demo_index.json ./data/
COPY container_start.py audit_report.py build_demo_index.py ./
RUN mkdir -p data/runtime && chown 10001:10001 data/runtime
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 CMD ["python","-c","import os; from urllib.request import urlopen; urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/api/ready',timeout=3).close()"]
CMD ["python", "container_start.py"]

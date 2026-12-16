FROM python:3.12-slim
# LightGBM needs the OpenMP runtime.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml ./
COPY power_prices ./power_prices
COPY sql ./sql
COPY app.py ./
RUN pip install --no-cache-dir -e .
RUN useradd --create-home app && mkdir -p data reports && chown -R app data reports
USER app
EXPOSE 8501
HEALTHCHECK --start-period=20s CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8501/_stcore/health')"
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.headless=true"]

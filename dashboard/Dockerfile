# Imagen de la aplicación web (Streamlit en ECS Express Mode). No es una Lambda ni una etapa del
# pipeline, y no usa common/.
# Construir desde la raíz del repo: docker build -f dashboard/Dockerfile .
FROM public.ecr.aws/docker/library/python:3.14-slim

WORKDIR /app

COPY dashboard/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY dashboard/.streamlit/ .streamlit/
COPY dashboard/cliente_api.py dashboard/app.py ./

# Los print llegan a los logs sin esperar, y la aplicación no se ejecuta como root
ENV PYTHONUNBUFFERED=1
RUN useradd --create-home streamlit
USER streamlit

EXPOSE 8501
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501"]

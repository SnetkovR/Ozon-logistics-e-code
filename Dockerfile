FROM python:3.9-slim

WORKDIR /app

# Установка системных зависимостей для сборки C++
RUN apt-get update && apt-get install -y make g++

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY bin bin
COPY src src
COPY cpp cpp
COPY Makefile Makefile
COPY run.sh run.sh
RUN chmod +x run.sh

CMD ["./run.sh"]

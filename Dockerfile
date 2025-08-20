FROM python:3.9-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN chmod +x run.sh

# Copy the ready solution file directly to the target location
COPY solution.json /app/data/solution.json

CMD ["./run.sh"]

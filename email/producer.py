# from kafka import KafkaProducer
# import json
# from config import KAFKA_BOOTSTRAP, KAFKA_TOPIC

# producer = KafkaProducer(
#     bootstrap_servers=KAFKA_BOOTSTRAP,
#     value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8")
# )

# def send_to_kafka(complaint):
#     producer.send(KAFKA_TOPIC, complaint)
#     producer.flush()


def send_to_kafka(complaint):
    print("\n===== MOCK KAFKA OUTPUT =====")
    print(complaint)
    print("===== END =====\n")
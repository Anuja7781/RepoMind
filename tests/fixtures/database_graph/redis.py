import redis

client = redis.Redis(host="localhost")
client.set("session:123", "payload")
client.setex("cache:user:42", 3600, "active")

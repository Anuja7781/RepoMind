from influxdb_client import InfluxDBClient

client = InfluxDBClient(url="http://localhost:8086")
measurement = "cpu"
CREATE_RETENTION_POLICY = "30d"

from django.db import models


class Customer(models.Model):
    email = models.EmailField(unique=True)
    tenant = models.ForeignKey("Tenant", on_delete=models.CASCADE)

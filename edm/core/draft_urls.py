from django.urls import path
from . import draft_bin

urlpatterns=[
    path('bin',draft_bin.listing), path('withdraw',draft_bin.withdraw), path('restore',draft_bin.restore),
]

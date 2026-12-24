# Copyright (c) 2017 Ansible, Inc.
# All Rights Reserved.

from django.urls import re_path

from awx.api.views import (
    OAuth2TokenList,
    OAuth2TokenDetail,
)

urls = [
    re_path(r'^$', OAuth2TokenList.as_view(), name='o_auth2_token_list'),
    re_path(r'^(?P<pk>[0-9]+)/$', OAuth2TokenDetail.as_view(), name='o_auth2_token_detail'),
]

__all__ = ['urls']

# -*- coding: utf-8 -*-

# Copyright: (c) 2020, Ansible by Red Hat, Inc
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type


class ModuleDocFragment(object):

    # Automation Platform Controller documentation fragment
    DOCUMENTATION = r'''
options:
  host:
    description: The network address of your Automation Platform Controller host.
    env:
    - name: CONTROLLER_HOST
      deprecated:
        collection_name: 'awx.awx'
        version: '4.0.0'
        why: Collection name change
        alternatives: 'TOWER_HOST, AAP_HOSTNAME'
  username:
    description: The user that you plan to use to access inventories on the controller.
    env:
    - name: CONTROLLER_USERNAME
      deprecated:
        collection_name: 'awx.awx'
        version: '4.0.0'
        why: Collection name change
        alternatives: 'TOWER_USERNAME, AAP_USERNAME'
  password:
    description: The password for your controller user.
    env:
    - name: CONTROLLER_PASSWORD
      deprecated:
        collection_name: 'awx.awx'
        version: '4.0.0'
        why: Collection name change
        alternatives: 'TOWER_PASSWORD, AAP_PASSWORD'
  aap_token:
    description:
    - The OAuth token to use, sent as a Bearer token in the Authorization header.
    - When connecting through the AAP gateway, use a token issued by the gateway.
    env:
    - name: CONTROLLER_OAUTH_TOKEN
      deprecated:
        collection_name: 'awx.awx'
        version: '4.0.0'
        why: Collection name change
        alternatives: 'AAP_TOKEN'
    - name: TOWER_OAUTH_TOKEN
      deprecated:
        collection_name: 'awx.awx'
        version: '4.0.0'
        why: Collection name change
        alternatives: 'AAP_TOKEN'
    - name: AAP_TOKEN
    aliases: [ oauth_token, controller_oauthtoken, tower_oauthtoken ]
  verify_ssl:
    description:
    - Specify whether Ansible should verify the SSL certificate of the controller host.
    - Defaults to True, but this is handled by the shared module_utils code
    type: bool
    env:
    - name: CONTROLLER_VERIFY_SSL
      deprecated:
        collection_name: 'awx.awx'
        version: '4.0.0'
        why: Collection name change
        alternatives: 'TOWER_VERIFY_SSL, AAP_VALIDATE_CERTS'
    aliases: [ validate_certs ]
  request_timeout:
    description:
    - Specify the timeout Ansible should use in requests to the controller host.
    - Defaults to 10 seconds
    - This will not work with the export or import modules.
    type: float
    env:
    - name: CONTROLLER_REQUEST_TIMEOUT
      deprecated:
        collection_name: 'awx.awx'
        version: '4.0.0'
        why: Support for AAP variables
        alternatives: 'AAP_REQUEST_TIMEOUT'
    aliases: [ aap_request_timeout ]
  max_retries:
    description:
    - How many times a request is sent again after a connection error or an answer with HTTP status 500, 502, 503 or 504.
    - Only requests that cannot start or change anything twice are sent again (reads, PATCH, PUT, DELETE, and attaching or detaching by id).
      A request that creates or starts something is never sent again.
    - Use 0 to never send a request again.
    - Defaults to 5.
    - This will not work with the export or import modules.
    type: int
    env:
    - name: AAP_MAX_RETRIES
    aliases: [ aap_max_retries ]
  retry_backoff_factor:
    description:
    - Factor for the wait before each retry. The wait before retry I(n) is I(retry_backoff_factor) to the power I(n-1) seconds,
      multiplied by a random number between 0.5 and 1.5.
    - Has no effect when I(max_retries) is 0.
    - Defaults to 2.
    - This will not work with the export or import modules.
    type: int
    env:
    - name: AAP_RETRY_BACKOFF_FACTOR
    aliases: [ aap_retry_backoff_factor ]
notes:
- If no I(config_file) is provided we will attempt to use the tower-cli library
  defaults to find your host information.
- I(config_file) should be in the following format
    host=hostname
    username=username
    password=password
'''

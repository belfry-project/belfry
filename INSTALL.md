Table of Contents
=================

   * [Installing Belfry](#installing-belfry)
      * [The Belfry operator and the Helm chart](#the-belfry-operator-and-the-helm-chart)
   * [Installing the Belfry CLI](#installing-the-belfry-cli)
      * [Building the CLI Documentation](#building-the-cli-documentation)


# Installing Belfry

## The Belfry operator and the Helm chart

Belfry runs on Kubernetes. Install it with [belfry-operator](https://github.com/belfry-project/belfry-operator) or the [Helm chart](https://github.com/belfry-project/helm-charts), and see the [Belfry guides](https://belfry-project.github.io/docs/) for installing, upgrading and migrating from AWX.

The docker compose environment in [tools/docker-compose](./tools/docker-compose/README.md) is only for development and testing, and has no published release.

# Installing the Belfry CLI

`awx` is the command-line client for Belfry.  It:

* Uses naming and structure consistent with the AWX HTTP API
* Provides consistent output formats with optional machine-parsable formats
* To the extent possible, auto-detects API versions, available endpoints, and
  feature support across multiple versions of Belfry.

Potential uses include:

* Configuring and launching jobs/playbooks
* Checking on the status and output of job runs
* Managing objects like organizations, users, teams, etc...

Do not use `pip3 install awxkit`: the package on PyPI is the original AWX project's CLI and lacks the Belfry commands. Install the wheel attached to the [GitHub release](https://github.com/belfry-project/belfry/releases) of your Belfry version (replace `1.3.1` by your version):

    pip3 install https://github.com/belfry-project/belfry/releases/download/1.3.1/awxkit-1.3.1-py3-none-any.whl
    awx --help

From a checkout of this repository, `pip3 install ./awxkit` works too.

## Building the CLI Documentation

To build the docs, spin up a real Belfry server, `pip3 install sphinx sphinxcontrib-autoprogram`, and run:

    ~ cd awxkit/awxkit/cli/docs
    ~ TOWER_HOST=https://belfry.example.org TOWER_USERNAME=example TOWER_PASSWORD=secret make clean html
    ~ cd build/html/ && python -m http.server
    Serving HTTP on 0.0.0.0 port 8000 (http://0.0.0.0:8000/) ..

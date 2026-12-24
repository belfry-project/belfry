Do not run ``pip install awxkit``: the ``awxkit`` package on PyPI is the original AWX project's CLI, which lacks the Belfry commands (Belfry does not publish to PyPI). Install the version that matches your Belfry release from the files attached to the `GitHub release <https://github.com/belfry-project/belfry/releases>`_ (``awxkit-<version>-py3-none-any.whl``):

.. code:: bash

    pip install https://github.com/belfry-project/belfry/releases/download/$VERSION/awxkit-$VERSION-py3-none-any.whl

...where ``$VERSION`` is the version of Belfry you're running, for example ``1.3.1``. From a checkout of the Belfry repository, ``pip install ./awxkit`` installs the same thing. The command is still called ``awx``.

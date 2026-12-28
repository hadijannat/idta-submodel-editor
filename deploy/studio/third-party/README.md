# Python wheel notice supplement

The Eclipse BaSyx Python SDK 2.1.0 wheel omits the distribution's LICENSE and
NOTICE. Keep the two original files unchanged alongside the installed code.
They come from the [upstream 2.1.0 tag](https://github.com/eclipse-basyx/basyx-python-sdk/tree/5754d62e09f7cfdc993205534d06240e5746a076),
revision `5754d62e09f7cfdc993205534d06240e5746a076`.

| Upstream path | SHA-256 |
| --- | --- |
| [LICENSE](https://github.com/eclipse-basyx/basyx-python-sdk/blob/5754d62e09f7cfdc993205534d06240e5746a076/LICENSE) | `44b523c99a9f324fe974287c2538b70ee03fe0aa6d73e7dbb98614bcae13afe4` |
| [NOTICE](https://github.com/eclipse-basyx/basyx-python-sdk/blob/5754d62e09f7cfdc993205534d06240e5746a076/NOTICE) | `5ef42c2b39bca2578b8bbb8217296733481ec29c53804cf81fedbec7e60f6612` |

For an upgrade, check the wheel's own notices first. If a supplement remains
necessary, compare the installed SDK files with the new tag, check the generated
version module for the originating commit and update both the supplement and
its verification test. The candidate verifier requires the installed version
and the version on the notice directory to agree.

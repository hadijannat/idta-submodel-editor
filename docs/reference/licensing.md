# Licensing and distribution

The project's own editor, Supplier Studio, service and PLC4X bridge code in this revision are available under the [Mozilla Public License 2.0](https://www.mozilla.org/en-US/MPL/2.0/) (`MPL-2.0`). The licence allows commercial use. Its source-sharing obligations apply at file level.

| What you do | What to provide under MPL 2.0 |
| --- | --- |
| Run a copy or adapt it within your organization | You can keep internal changes private. |
| Build a separate ERP connector that calls the API | You can choose the terms for separate files that contain no covered code. |
| Send a customer a modified editor or appliance | Give the recipient access to the matching covered source, including modified files and new files containing covered code. Retain the notices. |
| Host a service | Running server code alone does not trigger MPL distribution. Sending compiled JavaScript to browsers does. Make the covered frontend source available to those recipients. |

A buyer's requirements or a supplier's product values do not become MPL code just because someone uses the editor. Check the rights to included templates, drawings, photographs and other input materials separately.

## Identify the version

Copies previously supplied under MIT keep that grant. See the [earlier revision](https://github.com/hadijannat/idta-submodel-editor/tree/0d2730a9733ff87bb1af86e6aa885637cc14cd97) and the [preserved MIT notice](https://github.com/hadijannat/idta-submodel-editor/blob/main/LICENSES/MIT.txt). Preserve that notice when redistributing the earlier material. New MPL-only contributions do not inherit an extra MIT option.

Use the actual commit or release you built. A package version alone can span multiple commits. For a fork, include your own changes in the source you supply.

## Ship a matching build

1. Review the files you intend to distribute. Exclude credentials, private customer data and materials you cannot redistribute. Commit the intended changes and build from a clean checkout.
2. Keep `LICENSE.txt`, `LICENSES/MIT.txt`, copyright notices and third-party credits with the source. From the repository root, an example for a reviewed, fully redistributable revision is

    ```sh
    git status --short
    git rev-parse HEAD
    git archive --prefix=idta-submodel-editor/ --format=zip -o ../Source.zip HEAD
    ```

3. Give recipients the matching covered source under MPL 2.0. Supply the archive alongside the executable, or provide an accessible link to the exact source. Tell recipients where to find it. Make access timely and charge at most the cost of providing the source. Verify the link or archive as a recipient.
4. Check the notices in each artifact. The release page, installer or deployment instructions should identify the exact revision and source location. A moving branch link or a source map alone is insufficient.

| Artifact | Where to check |
| --- | --- |
| Browser editor and Studio | Open **Licence and source**. Keep the project notice, Inter licence and generated dependency list in `studio-assets/`. For a hosted build, put the source location in the notice before building. |
| macOS app | Open **Supplier Studio → Acknowledgements**. Supply the matching archive with the app. |
| Managed Studio candidate | Match the signed [runtime inventory and notices](studio-candidate.md#review-the-runtime-inventory) to the shipped image. Review the offline buyer wheels separately. |
| Backend container | Check `/app/app/NOTICE.txt`, the source under `/app` and the reference credits under `app/services/studio/resources/`. |
| PLC4X bridge | Check `META-INF/NOTICE.txt` in the packaged application resources. Supply the matching source with the JAR or image. |

## Check separate terms

- **Reference materials.** The [IDTA templates and adapted guidance](https://github.com/hadijannat/idta-submodel-editor/blob/main/backend/app/services/studio/resources/NOTICE.md) carry their own credits and [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) terms. Preserve the source references, credit the creators and identify changes. IDTA has not endorsed this editor or certified its output.
- **Fonts and libraries.** Inter retains its [SIL Open Font License](https://github.com/hadijannat/idta-submodel-editor/blob/main/frontend/public/studio-assets/Inter-LICENSE.txt). Check the notices and licence obligations of each dependency you ship. The web build's dependency list covers bundled web modules only.
- **PDF processing.** The full backend includes [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html), available under the AGPL or a commercial licence. Review [Artifex's licensing options](https://artifex.com/licensing) before deploying or distributing that combination, including as a hosted service. The standalone Mac validator has a separate dependency list and does not require PyMuPDF.

For the governing terms, read the [licence text](https://www.mozilla.org/en-US/MPL/2.0/), especially sections 1 and 3. [Mozilla's FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/) explains private changes, larger works and browser delivery. Seek legal advice for the specific combination you plan to ship.

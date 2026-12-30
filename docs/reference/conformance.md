# Classic export checks

**60 of 75 published lines** met the checks below for both required and expanded synthetic data in all three formats. Some fixtures use recorded test choices. Check the separate [unattended catalogue results](studio-guides.md), the actual business values and the receiving software before choosing a delivery route.

The [input snapshot](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd) covers 75 published and 9 deprecated lines. Each entry uses the newest patch of its release line. The runner checks source file hashes before using the editor HTTP API.

## How to read the tests

- **Required** uses synthetic values in mandatory fields and new product identifiers.
- **Expanded** also populates optional fields, exercises repetitions and sends a small text attachment for each selected File. A mutually exclusive group uses its first alternative. Capabilities receive translated names and descriptions. Events receive a direction, state, topic and intervals. These changes apply to the model only. Read-only elements count as partial coverage.
- **Examples** keeps the original example field values. Many templates intentionally leave mandatory fields empty.
- **Choices** records decisions made for this test only. Assets confirms additional asset IDs. Text accepts the text type for otherwise untyped empty Property lists. Concepts selects the first definition in a source conflict and still flags differences against the original inventory.

### Published results

| Profile | Format | Forms accepted | Downloads | Checks met | CLI 3.0 passes |
|---|---|---:|---:|---:|---:|
| Required | Standalone JSON | 73 / 75 | 73 | 67 | 67 |
| Required | AASX with JSON | 73 / 75 | 65 | 60 | 59 |
| Required | AASX with XML | 73 / 75 | 64 | 60 | 0 |
| Expanded | Standalone JSON | 73 / 75 | 73 | 67 | 70 |
| Expanded | AASX with JSON | 73 / 75 | 68 | 63 | 65 |
| Expanded | AASX with XML | 73 / 75 | 67 | 63 | 0 |
| Examples | Standalone JSON | 8 / 75 | 8 | 8 | 8 |
| Examples | AASX with JSON | 8 / 75 | 3 | 3 | 3 |
| Examples | AASX with XML | 8 / 75 | 3 | 3 | 0 |

The separate aas-test-engines 1.0.3 check targets AAS 3.0. Among 424 downloads it returned 272 passes and 134 errors limited to the AAS 3.1 XML namespace. The number of files with substantive messages that also occurred on the original was 5. 13 had at least one new message and 0 lacked a source counterpart. Message matches alone cannot establish cause.

### Release lines

Each cell lists **standalone JSON / AASX with JSON / AASX with XML** in that order. The separate 3.0 result never substitutes for the AAS 3.1 checks.

- **OK** means the AAS 3.1 SDK, requested fields, instance IDs, concept comparison and encoding checks succeeded. Packages also passed an independent BaSyx read and attachment checks. JSON has no embedded attachments. These results do not establish template certification or buyer acceptance.
- **Form** means the form was rejected before download. **Hold** means the server refused that export. **Source** means a source element, name or concept definition could not be preserved. **Part** marks limited input coverage.
- **CD** marks a difference in the original concept inventory. **AAS** marks a 3.1 model problem. **Read** means a strict reader problem. **Diff** marks a cross-format model difference.
- **ID**, **Data** and **File** mark an identity, submitted value or attachment mismatch.

#### Published

| IDTA and release | Name | Required | Expanded | Examples | Choices |
|---|---|---|---|---|---|
| [02001@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/MTP/1/0/3) | MTP | OK / Hold / Hold | OK / Hold / Hold | OK / Hold / Hold | — |
| [02002@1.0.4](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Contact%20Information/1/0/4) | Contact Information | OK / OK / OK | OK / OK / OK | Form | — |
| [02003@2.0.4](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Technical_Data/2/0/4) | Technical_Data | OK / OK / OK | OK / OK / OK | Form | — |
| [02004@2.0.4](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Handover%20Documentation/2/0/4) | Handover Documentation | OK / OK / OK | OK / OK / OK | Form | — |
| [02005@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Provision%20of%20Simulation%20Models/1/0/2) | Provision of Simulation Models | OK / OK / OK | OK / OK / OK | Form | — |
| [02005@1.1.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Provision%20of%20Simulation%20Models/1/1/2) | Provision of Simulation Models | OK / Hold / Hold | OK / OK / OK | Form | — |
| [02006@3.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20nameplate/3/0/3) | Digital nameplate | OK / OK / OK | OK / OK / OK | Form | — |
| [02006@4.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20nameplate/4/0) | Digital nameplate | OK / OK / OK | OK / OK / OK | Form | — |
| [02007@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Software%20Nameplate/1/0/3) | Software Nameplate | OK / OK / OK | OK / OK / OK | Form | — |
| [02008@1.1.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Time%20Series%20Data/1/1/3) | Time Series Data | OK / OK / OK | OK / OK / OK | Form | — |
| [02009@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/OPC%20UA%20Server%20Datasheet/1/0/2) | OPC UA Server Datasheet | OK / Hold / Hold | OK / OK / OK | Form | — |
| [02010@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Service%20Request%20Notification/1/0/3) | Service Request Notification | OK / OK / OK | OK / OK / OK | Form | — |
| [02011@1.1.4](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Hierarchical%20Structures%20enabling%20Bills%20of%20Material/1/1/4) | Hierarchical Structures enabling Bills of Material | OK / OK / OK | OK / OK / OK | Form | — |
| [02011@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Hierarchical%20Structures%20enabling%20Bills%20of%20Material/Extension%20based%20on%20IEC%2081346/1/0/3) | Hierarchical Structures enabling Bills of Material~Extension based on IEC 81346 | OK / OK / OK | OK / OK / OK | Form | — |
| [02012@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/DEXPI/1/0/2) | DEXPI | OK / Hold / Hold | OK / OK / OK | OK / Hold / Hold | — |
| [02013@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Reliability/1/0/3) | Reliability | OK / OK / OK | OK / OK / OK | Form | — |
| [02014@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Functional%20Safety/1/0/3) | Functional Safety | OK / OK / OK | OK / OK / OK | Form | — |
| [02015@2.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Control%20Component%20Type/2/0/3) | Control Component Type | OK / OK / OK | OK / OK / OK | Form | — |
| [02016@2.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Control%20Component%20Instance/2/0/2) | Control Component Instance | OK / OK / OK | OK / OK / OK | Form | — |
| [02017@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Asset%20Interfaces%20Description/1/0/1) | Asset Interfaces Description | OK / OK / OK | OK / OK / OK | Form | — |
| [02017@1.1.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Asset%20Interfaces%20Description/1/1/2) | Asset Interfaces Description | OK / OK / OK | OK / OK / OK | Form | — |
| [02017@1.2.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Asset%20Interfaces%20Description/1/2/2) | Asset Interfaces Description | OK / OK / OK | OK / OK / OK | Form | Text |
| [02018@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Maintenance%20Instructions/1/0/2) | Maintenance Instructions | OK / OK / OK | OK / OK / OK | Form | — |
| [02019@1.0.4](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Plant%20Asset%20Management%20Specification%20Sheet/1/0/4) | Plant Asset Management Specification Sheet | OK / OK / OK | OK / OK / OK | OK / OK / OK | — |
| [02020@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Capability%20Description/1/0/3) | Capability Description | OK / OK / OK | OK / OK / OK | Form | — |
| [02021@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Sizing%20of%20Power%20Drive%20Trains/1/0/3) | Sizing of Power Drive Trains | OK / OK / OK | OK / OK / OK | Form | — |
| [02022@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Wireless%20Communication/1/0/3) | Wireless Communication | OK / OK / OK | OK / OK / OK | Form | — |
| [02023@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Carbon%20Footprint/1/0/3) | Carbon Footprint | OK / OK / OK | OK / OK / OK | Form | — |
| [02026@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Provision%20of%203D%20Models/1/0/3) | Provision of 3D Models | AAS / Hold / Hold | AAS / Hold / Hold | Form | — |
| [02027@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Asset%20Interfaces%20Mapping%20Configuration/1/0/2) | Asset Interfaces Mapping Configuration | OK / Hold / Hold | OK / Hold / Hold | OK / Hold / Hold | — |
| [02027@2.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Asset%20Interfaces%20Mapping%20Configuration/2/0/1) | Asset Interfaces Mapping Configuration | OK / OK / OK | OK / OK / OK | Form | — |
| [02029-1@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/sensor4.0/Part%201%20Measurement%20Value/1/0/2) | sensor4.0~Part 1 Measurement Value | OK / Hold / Hold | OK / Hold / Hold | OK / Hold / Hold | — |
| [02031-1@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Process%20Parameters%20Type/1/0) | Process Parameters Type | OK / OK / OK | OK / OK / OK | Form | — |
| [02031-2@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Process%20Parameters%20Instance/1/0) | Process Parameters Instance | OK / OK / OK | OK / OK / OK | Form | — |
| [02032@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Inspection%20Documents%20of%20Steel%20Products/1/0/1) | Inspection Documents of Steel Products | OK / OK / OK | OK / OK / OK | Form | — |
| [02034@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Creation%20and%20Classification%20of%20Materials/1/0/1) | Creation and Classification of Materials | OK / OK / OK | OK / OK / OK | OK / OK / OK | — |
| [02035-1@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Battery%20Passport/1_Digital%20Nameplate/1/0/1) | Digital Battery Passport~1_Digital Nameplate | OK / OK / OK | OK / OK / OK | Form | — |
| [02035-2@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Battery%20Passport/2_Handover%20Documentation/1/0/2) | Digital Battery Passport~2_Handover Documentation | OK / OK / OK | OK / OK / OK | Form | — |
| [02035-3@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Battery%20Passport/3_Product%20Carbon%20Footprint/1/0/2) | Digital Battery Passport~3_Product Carbon Footprint | OK / OK / OK | OK / OK / OK | Form | — |
| [02035-4@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Battery%20Passport/4_Technical%20Data/1/0/2) | Digital Battery Passport~4_Technical Data | OK / Hold / Hold | OK / Hold / Hold | Form | — |
| [02035-5@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Battery%20Passport/5_Product%20Condition/1/0/2) | Digital Battery Passport~5_Product Condition | Source | Source | Source | Assets |
| [02035-6@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Battery%20Passport/6_Material%20Composition/1/0/2) | Digital Battery Passport~6_Material Composition | Source | Source | Source | — |
| [02035-7@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Battery%20Passport/7_Circularity/1/0/2) | Digital Battery Passport~7_Circularity | OK / OK / OK | OK / OK / OK | Form | — |
| [02036@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Product%20Change%20Notifications/1/0/1) | Product Change Notifications | OK / OK / OK | OK / OK / OK | Form | — |
| [02037-1@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Automation%20Engineering/Part%201%20Schematic/1/0) | Automation Engineering~Part 1 Schematic | OK / OK / OK | OK / OK / OK | Form | — |
| [02038-1@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Plastic%20and%20Rubber%20Moulds/Part%201%20Identification/1/0/3) | Plastic and Rubber Moulds~Part 1 Identification | OK / OK / OK | OK / OK / OK | Form | — |
| [02045@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Data%20Model%20for%20Asset%20Location/1/0/2) | Data Model for Asset Location | AAS / AAS / Hold | AAS / AAS / Hold | Form | — |
| [02046@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Worskstation%20Worker%20Matching%20Data/1/0/2) | Worskstation Worker Matching Data | OK / OK / OK | OK / OK / OK | Form | — |
| [02047@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Technical%20Data%20for%20Automated%20Guided%20Vehicles/1/0/3) | Technical Data for Automated Guided Vehicles | OK / OK / OK | OK / OK / OK | Form | — |
| [02048@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Predictive%20Maintenance/1/0/1) | Predictive Maintenance | CD / CD / CD | CD / CD / CD | Form | Concepts |
| [02049@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Quality%20Control%20for%20Machining/1/0/2) | Quality Control for Machining | CD / CD / CD | CD / CD / CD | Form | Concepts |
| [02050@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Purchase%20Order/1/0/1) | Purchase Order | CD / CD / CD | CD / CD / CD | Form | Concepts |
| [02053@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Control%20Configuration%20and%20Parametrization%20for%20NC%20and%20CNC%20Machines/1/0/3) | Control Configuration and Parametrization for NC and CNC Machines | OK / OK / OK | OK / OK / OK | Form | — |
| [02056@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Data%20Retention%20Policies/1/0/3) | Data Retention Policies | OK / OK / OK | OK / OK / OK | Form | — |
| [02058@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Artificial%20Intelligence%20Dataset/1/0/2) | Artificial Intelligence Dataset | OK / OK / OK | OK / OK / OK | Form | — |
| [02059@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Artificial%20Intelligence%20Deployment/1/0/2) | Artificial Intelligence Deployment | OK / OK / OK | OK / OK / OK | Form | — |
| [02060@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Artificial%20Intelligence%20Model%20Nameplate/1/0/2) | Artificial Intelligence Model Nameplate | CD / CD / CD | CD / CD / CD | Form | Concepts |
| [02062@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Interface%20Connector/1/0) | Interface Connector | OK / OK / OK | OK / OK / OK | Form | — |
| [02063@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Intelligent%20Information%20%20for%20Use/1/0/3) | Intelligent Information  for Use | OK / OK / OK | OK / OK / OK | Form | — |
| [02064@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Safety%20Instrumented%20Functions/Part%201%20Safety%20Instrumented%20Function/1/0/1) | Safety Instrumented Functions~Part 1 Safety Instrumented Function | OK / OK / OK | OK / OK / OK | Form | — |
| [02065-1@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Quality%20Documents/Part%201%20Core%20Elements/1/0/3) | Digital Quality Documents~Part 1 Core Elements | OK / OK / OK | OK / OK / OK | Form | — |
| [02066@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Process%20Variables%20for%20Manufacturing%20Key%20Performance%20Indicators/1/0/1) | Process Variables for Manufacturing Key Performance Indicators | OK / OK / OK | OK / OK / OK | Form | — |
| [02067@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Production%20Calendar/1/0/2) | Production Calendar | OK / OK / OK | OK / OK / OK | OK / Hold / Hold | — |
| [02068@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Provision%20of%20Company%20Data/1/0/3) | Provision of Company Data | OK / OK / OK | OK / OK / OK | OK / OK / OK | — |
| [02075@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Factory%20Automation%20Data%20for%20Plant%20Planning/1/0/2) | Factory Automation Data for Plant Planning | OK / OK / OK | OK / OK / OK | Form | — |
| [02076@1.0.3](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Energy%20Flexibility%20Data%20Model/1/0/3) | Energy Flexibility Data Model | OK / OK / OK | OK / OK / OK | Form | — |
| [02078-1@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/End%20of%20Life/Part%201%20Management/1/0) | End of Life~Part 1 Management | OK / OK / OK | OK / OK / OK | Form | — |
| [02078-2@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/End%20of%20Life/Part%202%20Material%20Composition/1/0) | End of Life~Part 2 Material Composition | OK / OK / OK | OK / OK / OK | Form | — |
| [02078-3@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/End%20of%20Life/Part%203%20Circularity%20Information/1/0) | End of Life~Part 3 Circularity Information | OK / OK / OK | OK / OK / OK | Form | — |
| [02079@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Safety%20Instrumented%20Functions/Part%203%20Safety%20Instrumented%20System%20Device/1/0/1) | Safety Instrumented Functions~Part 3 Safety Instrumented System Device | OK / OK / OK | OK / OK / OK | Form | — |
| [02080@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Material%20Data%20for%20Plastic%20Waste/1/0/2) | Material Data for Plastic Waste | OK / OK / OK | OK / OK / OK | Form | — |
| [02096@1.0.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Safety%20Instrumented%20Functions/Part%204%20Equipment%20Under%20Control/1/0/1) | Safety Instrumented Functions~Part 4 Equipment Under Control | OK / OK / OK | OK / OK / OK | Form | — |
| [02097@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Safety%20Instrumented%20Functions/Part%202%20Safety%20Instrumented%20System/1/0) | Safety Instrumented Functions~Part 2 Safety Instrumented System | OK / OK / OK | OK / OK / OK | Form | — |
| [02099-1@1.0.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Product%20Passport/Digital%20Product%20Passport%20Part-1/1/0/2) | Digital Product Passport~Digital Product Passport Part-1 | OK / OK / OK | OK / OK / OK | Form | — |
| [02102@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Fire%20Protection%20on%20Railway%20Vehicles/1/0) | Fire Protection on Railway Vehicles | OK / OK / OK | OK / OK / OK | Form | — |

#### Deprecated

| IDTA and release | Name | Required | Expanded | Examples | Choices |
|---|---|---|---|---|---|
| [02003@1.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/deprecated/Technical_Data/1/1) | Technical_Data | OK / OK / OK | OK / OK / OK | Form | — |
| [02003@1.2.1](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/deprecated/Technical_Data/1/2/1) | Technical_Data | OK / OK / OK | OK / OK / OK | Form | — |
| [02004@1.2](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/deprecated/Handover%20Documentation/1/2) | Handover Documentation | OK / OK / OK | OK / OK / OK | Form | — |
| [02006@2.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/deprecated/Digital%20nameplate/2/0) | Digital nameplate | AAS / AAS / Hold | OK / OK / OK | Form | — |
| [02011@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/deprecated/Hierarchical%20Structures%20enabling%20Bills%20of%20Material/1/0) | Hierarchical Structures enabling Bills of Material | Source | Source | Source | — |
| [02015@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/deprecated/Control%20Component%20Type/1/0) | Control Component Type | AAS / AAS / Hold | AAS / AAS / Hold | Form | — |
| [02016@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/deprecated/Control%20Component%20Instance/1/0) | Control Component Instance | AAS / AAS / Hold | AAS / AAS / Hold | Form | — |
| [02023@0.9](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/deprecated/Carbon%20Footprint/0/9) | Carbon Footprint | Hold / Hold / Hold | Hold / Hold / Hold | Form | — |
| [ZVEI@1.0](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/deprecated/ZVEI_Digital_Nameplate/1/0) | ZVEI_Digital_Nameplate | OK / OK / OK | OK / OK / OK | Form | — |

## Repeat this check

The table uses the default JSON routes and checked XML. For a separate trial
with the [checked JSON formats](api-endpoints.md#choose-the-encoding-inside-aasx),
add `--checked-json` to the audit command and use a separate output file.
The resulting report marks `checkedJson` as true. Keep the approved baseline
on the default routes so a refused download cannot be mistaken for an improvement
in the checked file count.

Run the following commands at the repository root in an isolated Python 3.11 environment. Use a local Git checkout of the IDTA repository that contains the pinned commit. The complete output includes the editor revision, test fixture hashes, per-file diagnostics and download timings.

```sh
python -m pip install -c backend/constraints-classic.txt -r backend/requirements.txt
cd backend
python -m scripts.audit_classic /path/to/submodel-templates --output /tmp/conformance.json
python -m scripts.classic_table /tmp/conformance.json --check
```

Review result changes in the generated table and the per-line fingerprints. To regenerate both after review, run the last command without `--check`. The comparison excludes elapsed time, ZIP timestamps and local paths. A changed fingerprint requires inspection of the full JSON before adopting a new baseline.

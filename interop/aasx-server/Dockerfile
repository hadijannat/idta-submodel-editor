# SPDX-License-Identifier: MPL-2.0
FROM mcr.microsoft.com/dotnet/sdk@sha256:1dfdb27e9c2c345cb598925ccf6b13719ecfebea8467bd4745c23a3c108cdf84 AS build
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 \
    NUGET_XMLDOC_MODE=skip
WORKDIR /s
COPY src/AasCore.Aas3_1/ src/AasCore.Aas3_1/
COPY src/AasxCsharpLibrary/ src/AasxCsharpLibrary/
RUN dotnet restore src/AasxCsharpLibrary/AasxCsharpLibrary.csproj \
      --source https://api.nuget.org/v3/index.json \
 && dotnet build src/AasxCsharpLibrary/AasxCsharpLibrary.csproj \
      -c Release --no-restore -p:ContinuousIntegrationBuild=true

FROM adminshellio/aasx-server-blazor-for-demo@sha256:220a9599b359c20a096cf54b506ac5f246898e9f01e35fbd938fe1d33e25a4fe
COPY --from=build /s/src/AasxCsharpLibrary/bin/Release/net9.0/AasxCsharpLibrary.dll \
                  /s/src/AasxCsharpLibrary/bin/Release/net9.0/AasxCsharpLibrary.pdb \
                  /AasxServerBlazor/
LABEL org.opencontainers.image.title="aasx-server-blazor (modified local build profile)" \
      org.opencontainers.image.description="MODIFIED local profile: stock demo image with AasxCsharpLibrary.dll/.pdb rebuilt from Eclipse AASX Server including AdminShellPackageEnv.cs fix applied by build.py; entrypoint unchanged" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/eclipse-aaspe/server/tree/b092dbed87d6dcb38a77d9b972d49f270e3bc0a9" \
      org.opencontainers.image.revision="b092dbed87d6dcb38a77d9b972d49f270e3bc0a9" \
      org.opencontainers.image.base.name="adminshellio/aasx-server-blazor-for-demo@sha256:220a9599b359c20a096cf54b506ac5f246898e9f01e35fbd938fe1d33e25a4fe"

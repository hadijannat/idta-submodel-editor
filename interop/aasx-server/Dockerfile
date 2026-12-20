# SPDX-License-Identifier: MPL-2.0
FROM mcr.microsoft.com/dotnet/sdk@sha256:1dfdb27e9c2c345cb598925ccf6b13719ecfebea8467bd4745c23a3c108cdf84 AS build
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 \
    NUGET_XMLDOC_MODE=skip
WORKDIR /s
COPY src/AasCore.Aas3_1/AasCore.Aas3_1.csproj \
     src/AasxCsharpLibrary/AasxCsharpLibrary.csproj \
     src/Contracts/Contracts.csproj \
     src/AasxServerDB/AasxServerDB.csproj ./
ENV SG=/root/.nuget/packages/sourcegear.sqlite3/3.55.0
RUN for p in AasCore.Aas3_1 AasxCsharpLibrary Contracts AasxServerDB; do \
      mkdir -p src/$p && mv $p.csproj src/$p/; done \
 && f=src/AasxServerDB/AasxServerDB.csproj && test -f "$f" \
 && o='<PackageReference Include="SQLitePCLRaw.lib.e_sqlite3" Version="2.1.10" />' \
 && n='<PackageReference Include="SourceGear.sqlite3" Version="3.55.0" />' \
 && test "$(grep -cF "$o" "$f")" -eq 1 \
 && sed -i "s|$o|$n|" "$f" \
 && test "$(grep -cF "$n" "$f")" -eq 1 && ! grep -q 'SQLitePCLRaw\.lib\.e_sqlite3' "$f" \
 && grep -qF '<PackageReference Include="SQLitePCLRaw.provider.e_sqlite3" Version="2.1.10" />' "$f" \
 && cp "$f" /tmp/AasxServerDB.csproj \
 && dotnet restore "$f" \
      --source https://api.nuget.org/v3/index.json -p:NuGetAudit=true \
 && echo "1573bbeb85c72aba1d430b1d8015b89a16b3db7a158646eb04351e038378337a  $SG/runtimes/linux-arm64/native/libe_sqlite3.so" | sha256sum -c - \
 && mkdir -p /out && cp "$SG/runtimes/linux-arm64/native/libe_sqlite3.so" "$SG/LICENSE.txt" /out/
RUN echo "e8eaf212bd44a19d82934ccd6ce3411c48513a5a68bfd7a18c442201a0edd73c  /root/.nuget/packages/sourcegear.sqlite3/3.55.0/runtimes/linux-x64/native/libe_sqlite3.so" | sha256sum -c - \
 && cp /root/.nuget/packages/sourcegear.sqlite3/3.55.0/runtimes/linux-x64/native/libe_sqlite3.so /out/libe_sqlite3-x64.so
COPY src/AasCore.Aas3_1/ src/AasCore.Aas3_1/
COPY src/AasxCsharpLibrary/ src/AasxCsharpLibrary/
COPY src/Contracts/ src/Contracts/
COPY src/AasxServerDB/ src/AasxServerDB/
RUN cp /tmp/AasxServerDB.csproj src/AasxServerDB/AasxServerDB.csproj \
 && dotnet build src/AasxServerDB/AasxServerDB.csproj \
      -c Release --no-restore -p:ContinuousIntegrationBuild=true

FROM adminshellio/aasx-server-blazor-for-demo@sha256:220a9599b359c20a096cf54b506ac5f246898e9f01e35fbd938fe1d33e25a4fe
COPY --from=build /s/src/AasxCsharpLibrary/bin/Release/net9.0/AasxCsharpLibrary.dll \
                  /s/src/AasxCsharpLibrary/bin/Release/net9.0/AasxCsharpLibrary.pdb \
                  /s/src/AasxServerDB/bin/Release/net9.0/AasxServerDB.dll \
                  /s/src/AasxServerDB/bin/Release/net9.0/AasxServerDB.pdb \
                  /AasxServerBlazor/
COPY --from=build /out/libe_sqlite3.so /AasxServerBlazor/runtimes/linux-arm64/native/libe_sqlite3.so
COPY --from=build /out/LICENSE.txt /AasxServerBlazor/licenses/SourceGear.sqlite3/LICENSE.txt
COPY --from=build /out/libe_sqlite3-x64.so /AasxServerBlazor/runtimes/linux-x64/native/libe_sqlite3.so
ENV AASX_SQLITE_PROVIDER=embedded
LABEL org.opencontainers.image.title="aasx-server-blazor (modified local build profile)" \
      org.opencontainers.image.description="MODIFIED local profile: stock demo image with AasxCsharpLibrary.dll/.pdb and AasxServerDB.dll/.pdb rebuilt from Eclipse AASX Server including local fidelity fixes applied by build.py; linux-arm64 and linux-x64 native libe_sqlite3.so replaced with SourceGear.sqlite3 3.55.0 (SHA256-verified; attribution: SourceGear.sqlite3 by SourceGear, SQLite public domain, license at /AasxServerBlazor/licenses/SourceGear.sqlite3/LICENSE.txt); managed SQLitePCLRaw provider 2.1.10 retained; Other runtime identifiers retain the upstream libraries; entrypoint unchanged" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/eclipse-aaspe/server/tree/b092dbed87d6dcb38a77d9b972d49f270e3bc0a9" \
      org.opencontainers.image.revision="b092dbed87d6dcb38a77d9b972d49f270e3bc0a9" \
      org.opencontainers.image.base.name="adminshellio/aasx-server-blazor-for-demo@sha256:220a9599b359c20a096cf54b506ac5f246898e9f01e35fbd938fe1d33e25a4fe"

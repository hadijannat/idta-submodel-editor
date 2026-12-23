// SPDX-License-Identifier: MPL-2.0
using System.IO.Compression;
using System.Xml.Linq;
using System.IO.Packaging;
using System.Net.Mime;
using System.Text.Json.Nodes;
using AdminShellNS;
using System.Reflection;

var init = Assembly.Load("AasxServerDB")
    .GetType("AasxServerDB.SqliteProviderInitializer", throwOnError: true)!;
(init.GetMethod("Initialize", BindingFlags.Public | BindingFlags.Static)
    ?? throw new MissingMethodException("Initialize")).Invoke(null, null);
var ver = (string?)(init.GetProperty("ActiveLibraryVersion")
    ?? throw new MissingMemberException("ActiveLibraryVersion")).GetValue(null);
Console.WriteLine($"SQLite version: {ver}");
if (ver != "3.55.0")
    throw new InvalidOperationException($"Expected SQLite 3.55.0, got '{ver}'");

foreach (var t in new[] { "File", "Blob" })
{
    foreach (var (sv, ann) in new (string?, string?)[] { (null, "text/plain"), ("x", ""), ("x", null) })
    {
        var bad = new System.Collections.Generic.List<AasxServerDB.Entities.ValueSet>
            { new() { SMEId = 1, SValue = sv!, Annotation = ann! } };
        try
        {
            AasxServerDB.CrudOperator.GetValue(new AasxServerDB.Entities.SMESet { Id = 1, SMEType = t, TValue = "S" }, bad);
            throw new System.Exception($"{t} accepted malformed row ({sv ?? "null"}, {ann ?? "null"})");
        }
        catch (System.InvalidOperationException e) when (e.Message.StartsWith("Malformed")) { }
    }
    var ok = new System.Collections.Generic.List<AasxServerDB.Entities.ValueSet>
        { new() { SMEId = 1, SValue = "", Annotation = "@present" } };
    System.Collections.Generic.List<string[]>? r =
        AasxServerDB.CrudOperator.GetValue(new AasxServerDB.Entities.SMESet { Id = 1, SMEType = t, TValue = "S" }, ok);
    if (r is not [["", "@present"]]) throw new System.InvalidOperationException($"{t} rejected or misreported genuine empty @present row");
}
Console.WriteLine("File/Blob guard checks passed");

{
    var m = typeof(AasxServerDB.CrudOperator).GetMethod("CreateSME", BindingFlags.NonPublic | BindingFlags.Static)!;
    string J(string v) => $"{{\"type\":\"ModelReference\",\"keys\":[{{\"type\":\"ConceptDescription\",\"value\":\"{v}\"}}]}}";
    object? Run(string? sem)
    {
        var o = new Dictionary<string, string>();
        if (sem != null) o["SemanticReference"] = sem;
        return m.Invoke(null, new object?[] {
            new AasxServerDB.Entities.SMESet { Id = 42, SMEType = "Cap", SemanticId = "urn:one" },
            new List<AasxServerDB.CrudOperator.SmeMerged>(), null,
            new Dictionary<int, Dictionary<string, string>> { [42] = o } });
    }
    foreach (var bad in new[] { null, J("urn:other") })
    {
        try { Run(bad); throw new Exception($"Expected InvalidOperationException for '{bad}'"); }
        catch (TargetInvocationException e) when (e.InnerException is InvalidOperationException) { }
    }
    var sid = ((AasCore.Aas3_1.ISubmodelElement)Run(J("urn:one"))!).SemanticId!;
    if (sid.Type != AasCore.Aas3_1.ReferenceTypes.ModelReference
        || sid.Keys[0].Type != AasCore.Aas3_1.KeyTypes.ConceptDescription
        || sid.Keys[0].Value != "urn:one")
        throw new Exception("Unexpected SemanticId");
}

const string Json = "/cases/one-json.aasx", Xml = "/cases/one-xml.aasx";
const string Logo = "/aasx/files/company-logo.svg", Mark = "/aasx/files/test-marking.svg";
const string ThumbRel = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail";
var tmp = Directory.CreateTempSubdirectory("rx4-");
try
{
    foreach (var src in new[] { Json, Xml })
    {
        var path = Path.Combine(tmp.FullName, Path.GetFileName(src));
        File.Copy(src, path, overwrite: true);

        using var zip = ZipFile.OpenRead(src);
        foreach (var indirect in new[] { false, true })
        {
            using var env = new AdminShellPackageEnv(path, indirect);
            var aas = env.AasEnv ?? throw new Exception("No AAS environment");
            if (aas.AssetAdministrationShells?.Count != 1
                || aas.Submodels?.Count != 1
                || aas.ConceptDescriptions?.Count != 35)
                throw new Exception($"Unexpected counts in {src} (indirect={indirect})");

            foreach (var name in new[] { Logo, Mark })
            {
                using var actual = env.GetLocalStreamFromPackage(name, FileMode.Open, FileAccess.Read)
                    ?? throw new Exception($"No stream for {name} in {src} (indirect={indirect})");
                var entry = zip.GetEntry(name.TrimStart('/'))
                    ?? throw new Exception($"Missing entry {name} in {src}");
                using var expected = entry.Open();

                if (!Bytes(actual).AsSpan().SequenceEqual(Bytes(expected)))
                    throw new Exception($"Content mismatch for {name} in {src} (indirect={indirect})");
            }
        }
    }

    CheckLegacyRejected(tmp.FullName);
    CheckSaved(tmp.FullName);
    CheckAdditional(tmp.FullName);
    CheckFresh(tmp.FullName);
    foreach (var indirect in new[] { false, true })
    {
        CheckThumbnail(tmp.FullName, indirect);
        CheckMalformed(tmp.FullName, indirect);
    }
}
finally
{
    tmp.Delete(recursive: true);
}

static byte[] Bytes(Stream s)
{
    using var ms = new MemoryStream();
    s.CopyTo(ms);
    return ms.ToArray();
}

void CheckThumbnail(string dir, bool indirect)
{
    var path = Path.Combine(dir, "thumb.aasx");
    File.Copy(Json, path, true);
    using (var zip = ZipFile.Open(path, ZipArchiveMode.Update))
    {
        var entry = zip.GetEntry("_rels/.rels") ?? throw new Exception("missing _rels/.rels");
        using var s = entry.Open();
        var doc = XDocument.Load(s);
        XNamespace ns = "http://schemas.openxmlformats.org/package/2006/relationships";
        doc.Root!.Add(new XElement(ns + "Relationship",
            new XAttribute("Id", "rThumbProbe"),
            new XAttribute("Type", ThumbRel),
            new XAttribute("Target", Logo)));
        s.SetLength(0);
        s.Position = 0;
        doc.Save(s);
    }

    byte[] logo;
    using (var zip = ZipFile.OpenRead(path))
    using (var ls = zip.GetEntry(Logo.TrimStart('/'))!.Open())
        logo = Bytes(ls);

    using var env = new AdminShellPackageEnv(path, indirect);
    var shells = env.AasEnv?.AssetAdministrationShells ?? throw new Exception("no shells");
    var thumb = shells.Single().AssetInformation.DefaultThumbnail ?? throw new Exception("no DefaultThumbnail");
    var thumbPath = thumb.Path;
    if (thumbPath != Logo)
        throw new Exception($"DefaultThumbnail.Path '{thumbPath}' != '{Logo}'");

    Uri uri = null!;
    using var ts = env.GetLocalThumbnailStream(ref uri) ?? throw new Exception("thumbnail stream null");
    if (!Bytes(ts).SequenceEqual(logo))
        throw new Exception("thumbnail bytes differ from zip logo");
}

void CheckMalformed(string dir, bool indirect)
{
    var path = Path.Combine(dir, "malformed.aasx");
    File.Copy(Json, path, true);
    using (var zip = ZipFile.Open(path, ZipArchiveMode.Update))
    {
        zip.GetEntry("aasx/data.json")?.Delete();
        using var w = new StreamWriter(zip.CreateEntry("aasx/data.json").Open());
        w.Write("{ \"assetAdministrationShells\": [ { oops ");
    }

    Exception? caught = null;
    try { using var env = new AdminShellPackageEnv(path, indirect); }
    catch (Exception ex) { caught = ex; }

    if (caught == null)
        throw new Exception("malformed JSON did not throw");
    if (!caught.Message.Contains("While reading spec from the "))
        throw new Exception($"unexpected message: {caught.Message}");

    using (File.Open(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
}

void CheckSaved(string dir)
{
    var src = Path.Combine(dir, "save-src.aasx");
    var dst = Path.Combine(dir, "saved.aasx");
    File.Copy(Json, src, true);

    using (var env = new AdminShellPackageEnv(src))
        if (!env.SaveAs(dst, prefFmt: AdminShellPackageEnv.SerializationFormat.Json))
            throw new Exception("SaveAs returned false");

    if (!JsonNode.DeepEquals(SpecJson(Json), SpecJson(dst)))
        throw new Exception("AAS JSON mismatch in saved.aasx");

    using var re = new AdminShellPackageEnv(dst);
    var aas = re.AasEnv ?? throw new Exception("No AAS environment");
    if (aas.AssetAdministrationShells?.Count != 1
        || aas.Submodels?.Count != 1
        || aas.ConceptDescriptions?.Count != 35)
        throw new Exception("Unexpected counts in saved.aasx");

    using var zip = ZipFile.OpenRead(Json);
    foreach (var name in new[] { Logo, Mark })
    {
        using var actual = re.GetLocalStreamFromPackage(name, FileMode.Open, FileAccess.Read)
            ?? throw new Exception($"No stream for {name} in saved.aasx");
        var entry = zip.GetEntry(name.TrimStart('/'))
            ?? throw new Exception($"Missing entry {name} in {Json}");
        using var expected = entry.Open();
        if (!Bytes(actual).AsSpan().SequenceEqual(Bytes(expected)))
            throw new Exception($"Content mismatch for {name} in saved.aasx");
    }
}

void CheckFresh(string dir)
{
    var src = Path.Combine(dir, "fresh-src.aasx");
    File.Copy(Json, src, true);
    var orig = SpecJson(src);

    using var source = new AdminShellPackageEnv(src);
    foreach (var (fmt, ext) in new[] {
        (AdminShellPackageEnv.SerializationFormat.Xml, ".xml"),
        (AdminShellPackageEnv.SerializationFormat.Json, ".json") })
    {
        var dst = Path.Combine(dir, $"fresh{ext}.aasx");
        using (var env = new AdminShellPackageEnv(source.AasEnv))
            if (!env.SaveAs(dst, writeFreshly: true, prefFmt: fmt))
                throw new Exception($"SaveAs({ext}) returned false");

        using var pkg = Package.Open(dst, FileMode.Open, FileAccess.Read);
        var spec = Spec(pkg);
        if (!spec.Uri.OriginalString.EndsWith(ext, StringComparison.OrdinalIgnoreCase))
            throw new Exception($"Spec part {spec.Uri} lacks {ext}");
        var expectedType = ext == ".json" ? "application/json" : MediaTypeNames.Text.Xml;
        if (spec.ContentType != expectedType)
            throw new Exception($"Spec MIME {spec.ContentType} != {expectedType} ({ext})");
        if (ext == ".json")
        {
            using var s = spec.GetStream(FileMode.Open, FileAccess.Read);
            if (!JsonNode.DeepEquals(orig, JsonNode.Parse(s)))
                throw new Exception("JSON payload differs from original");
        }
    }
}

PackagePart Spec(Package pkg)
{
    var o = pkg.GetRelationshipsByType("http://admin-shell.io/aasx/relationships/aasx-origin").Single();
    var origin = pkg.GetPart(PackUriHelper.ResolvePartUri(new Uri("/", UriKind.Relative), o.TargetUri));
    var r = origin.GetRelationshipsByType("http://admin-shell.io/aasx/relationships/aas-spec").Single();
    return pkg.GetPart(PackUriHelper.ResolvePartUri(origin.Uri, r.TargetUri));
}

JsonNode? SpecJson(string fn)
{
    using var pkg = Package.Open(fn, FileMode.Open, FileAccess.Read);
    using var s = Spec(pkg).GetStream(FileMode.Open, FileAccess.Read);
    return JsonNode.Parse(s);
}

void CheckLegacyRejected(string dir)
{
    var path = Path.Combine(dir, "legacy-preserve.aasx");
    File.Copy(Json, path, true);
    string legacy;
    using (var env = new AdminShellPackageEnv(path, false))
        legacy = System.Text.Json.JsonSerializer.Serialize(env.AasEnv, new System.Text.Json.JsonSerializerOptions
        {
            WriteIndented = true,
            DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull,
            ReferenceHandler = System.Text.Json.Serialization.ReferenceHandler.Preserve
        });
    if (!legacy.Contains("\"$id\""))
        throw new Exception("legacy serializer emitted no $id; control invalid");

    using (var zip = ZipFile.Open(path, ZipArchiveMode.Update))
    {
        zip.GetEntry("aasx/data.json")?.Delete();
        using var w = new StreamWriter(zip.CreateEntry("aasx/data.json").Open());
        w.Write(legacy);
    }

    var msgs = "";
    try { using var env = new AdminShellPackageEnv(path, false); }
    catch (Exception ex) { for (Exception? e = ex; e != null; e = e.InnerException) msgs += e.Message + "\n"; }

    if (msgs == "")
        throw new Exception("legacy $id JSON was accepted");
    if (!msgs.Contains("Unexpected property: $id"))
        throw new Exception($"unexpected rejection: {msgs}");

    using (File.Open(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
    File.Delete(path);
}

void CheckAdditional(string dir)
{
    var files = Directory.GetFiles("/cases", "*-json.aasx")
        .Where(f => Path.GetFileName(f) != "one-json.aasx")
        .OrderBy(f => f, StringComparer.Ordinal).ToArray();
    if (files.Length == 0) throw new Exception("No additional fixtures");
    foreach (var f in files)
    {
        var n = Path.GetFileNameWithoutExtension(f);
        var src = Path.Combine(dir, $"{n}-src.aasx");
        var dst = Path.Combine(dir, $"{n}-saved.aasx");
        File.Copy(f, src, true);
        using (var env = new AdminShellPackageEnv(src))
            if (!env.SaveAs(dst, prefFmt: AdminShellPackageEnv.SerializationFormat.Json))
                throw new Exception($"SaveAs returned false for {n}");
        using (var re = new AdminShellPackageEnv(dst))
            if (re.AasEnv == null) throw new Exception($"No AAS environment in {n}");
        if (!JsonNode.DeepEquals(SpecJson(f), SpecJson(dst)))
            throw new Exception($"AAS JSON mismatch for {n}");
    }
}

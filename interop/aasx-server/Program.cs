// SPDX-License-Identifier: MPL-2.0
using System.IO.Compression;
using System.Xml.Linq;
using AdminShellNS;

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

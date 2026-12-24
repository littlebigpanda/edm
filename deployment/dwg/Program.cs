// Offline DWG reader. The worker supplies only a fixed-name input inside its private job directory.
using ACadSharp;
using ACadSharp.IO;
using System.Text;
using System.Text.Json;

Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
const string input = "source.dwg";
const string output = "decoded.dxf";
try
{
#if SYNTHETIC_FILES
    if (args.Length == 1 && args[0] == "--sample")
    {
        var fixture = DxfReader.Read("fixture.dxf");
        // DXF imports can contain top-level sequence terminators. The DWG writer owns those.
        foreach (var block in fixture.BlockRecords)
            foreach (var e in block.Entities.Where(e => e.ObjectName == "SEQEND").ToArray())
                block.Entities.Remove(e);
        DwgWriter.Write("fixture.dwg", fixture);
        return 0;
    }
#endif
    if (args.Length == 1 && args[0] == "--sheet")
    {
        const string part = "part.dxf";
        if (!File.Exists(part) || new FileInfo(part).Length is < 80 or > 40 * 1024 * 1024)
            return 20;
        var sheet = DxfReader.Read(part);
        foreach (var block in sheet.BlockRecords)
        {
            if (!String.IsNullOrWhiteSpace(block.BlockEntity.XRefPath)) return 23;
            foreach (var e in block.Entities.Where(e => e.ObjectName == "SEQEND").ToArray())
                block.Entities.Remove(e);
        }
        if (sheet.ModelSpace.Entities.Count == 0 || File.Exists("source.dwg")) return 22;
        DwgWriter.Write("source.dwg", sheet);
        return new FileInfo("source.dwg").Length is > 80 and <= 20 * 1024 * 1024 ? 0 : 20;
    }
    if (args.Length != 0 || !File.Exists(input) || new FileInfo(input).Length is < 80 or > 20 * 1024 * 1024)
        return 20;
    using var stream = new FileStream(input, FileMode.Open, FileAccess.Read, FileShare.Read);
    Span<byte> head = stackalloc byte[6];
    stream.ReadExactly(head);
    string version = Encoding.ASCII.GetString(head);
    if (version is not ("AC1014" or "AC1015" or "AC1018" or "AC1021" or "AC1024" or "AC1027" or "AC1032"))
        return 21;
    stream.Position = 0;
    int warnings = 0;
    int errors = 0;
    void OnNotice(object sender, NotificationEventArgs notice)
    {
        if (notice.NotificationType == NotificationType.Error) errors++;
        else if (notice.NotificationType != NotificationType.None) warnings++;
    }
    var config = new DwgReaderConfiguration { Failsafe = false, KeepUnknownEntities = true };
    var doc = DwgReader.Read(stream, config, OnNotice);
    if (errors != 0 || doc.ModelSpace is null) return 22;
    long count = 0;
    foreach (var block in doc.BlockRecords)
    {
        if (!String.IsNullOrWhiteSpace(block.BlockEntity.XRefPath) || ((int)block.BlockEntity.Flags & 12) != 0)
            return 23;
        count += block.Entities.Count;
        if (count > 50000) return 20;
        foreach (var e in block.Entities)
        {
            if (e.ObjectName is "IMAGE" or "PDFUNDERLAY" or "DWFUNDERLAY" or "DGNUNDERLAY" or "OLE2FRAME"
                or "3DSOLID" or "BODY" or "REGION" or "MESH" or "3DFACE" or "SURFACE")
                return 23;
        }
    }
    using (var target = new CappedDxf(output))
    {
        DxfWriter.Write(target, doc, false, new DxfWriterConfiguration(), OnNotice);
    }
    if (errors != 0) return 22;
    Console.WriteLine(JsonSerializer.Serialize(new { version, count, warnings }));
    return 0;
}
catch (OutOfMemoryException) { return 20; }
catch (OverflowException) { return 20; }
catch (InvalidDataException) { return 22; }
#if SYNTHETIC_FILES
catch (Exception e) { Console.Error.WriteLine(e); return 22; }
#else
catch (Exception) { return 22; }
#endif

sealed class CappedDxf : FileStream
{
    const long Limit = 40L * 1024 * 1024;
    internal CappedDxf(string path) : base(path, FileMode.CreateNew, FileAccess.Write, FileShare.None) {}
    public override void Write(byte[] data, int offset, int count)
    {
        if (Position + count > Limit) throw new OverflowException();
        base.Write(data, offset, count);
    }
    public override void Write(ReadOnlySpan<byte> data)
    {
        if (Position + data.Length > Limit) throw new OverflowException();
        base.Write(data);
    }
    public override void WriteByte(byte b)
    {
        if (Position >= Limit) throw new OverflowException();
        base.WriteByte(b);
    }
}

using Npi.HostManager.Core;

if (args[0] == "activity-log-sensitive")
{
    var log = new HostActivityLog(args[1]);
    if (!log.Write(HostActivityEvent.OperationFailed, state: "password=secret",
                   jobId: "token=secret", operation: HostActivityOperation.Start,
                   version: "1.1\u0662.3", error: new InvalidOperationException("password=secret"), exitCode: 17))
        throw new InvalidOperationException("Could not write log.");
    Console.WriteLine("logged");
    return;
}

if (args[0] == "failure-log")
{
    var log = new HostActivityLog(args[4]);
    using var manager = new HostService(args[1], args[2], args[3], log);
    try { await manager.StartAsync(); }
    catch (Exception error)
    {
        log.Write(HostActivityEvent.OperationFailed, operation: HostActivityOperation.Start, error: error);
        Console.WriteLine("failed as expected");
        return;
    }
    throw new InvalidOperationException("Supervisor unexpectedly started.");
}

if (args[0] == "activity-log")
{
    var log = new HostActivityLog(args[1], maxBytes: 512);
    for (var index = 0; index < 12; index++)
        if (!log.Write(HostActivityEvent.HostStarted)) throw new InvalidOperationException("Could not write log.");
    if (!log.Write(HostActivityEvent.UpdateStateChanged, state: "succeeded",
                   jobId: "12345678-1234-1234-1234-123456789abc"))
        throw new InvalidOperationException("Could not write update event.");
    Console.WriteLine("logged");
    return;
}

if (args[0] == "verify-bundle")
{
    BaselineInstaller.VerifyBundle(args[1]);
    Console.WriteLine("verified");
    return;
}

if (args[0] == "install")
{
    await BaselineInstaller.InstallAsync(args[1], args[2], args[3], Console.WriteLine);
    Console.WriteLine("installed");
    return;
}

if (args[0] == "configured-lifecycle")
{
    using var manager = new HostService(args[1], supervisorOverride: args[2]);
    await manager.StartAsync();
    var status = await manager.StatusAsync();
    Console.WriteLine(status.GetProperty("ready").GetBoolean() ? "ready" : "not-ready");
    await manager.StopAsync();
    return;
}

if (args[0] == "configured-controller-lifecycle")
{
    using var manager = new HostService(args[1]);
    await manager.StartAsync();
    var status = await manager.StatusAsync();
    Console.WriteLine(status.GetProperty("ready").GetBoolean() ? "ready" : "not-ready");
    await manager.StopAsync();
    return;
}

if (args[0] == "configured-validate")
{
    using var manager = new HostService(args[1]);
    Console.WriteLine(manager.PythonExecutable);
    return;
}

if (args[0] is "lifecycle" or "update" or "controller-lifecycle" or "lifecycle-log" or "update-log")
{
    var activity = args[0] is "lifecycle-log" or "update-log" ? new HostActivityLog(args[4]) : null;
    using var manager = new HostService(args[1], args[2], args[0] == "controller-lifecycle" ? null : args[3], activity);
    await manager.StartAsync();
    var status = await manager.StatusAsync();
    Console.WriteLine(status.GetProperty("ready").GetBoolean() ? "ready" : "not-ready");
    if (args[0] == "controller-lifecycle")
        Console.WriteLine(status.GetProperty("supervisorUpdateAvailable").GetBoolean() ? "controller-ready" : "no-controller");
    if (args[0] is "update" or "update-log")
    {
        var pair = await manager.CheckAsync() ?? throw new InvalidOperationException("Missing pair.");
        Console.WriteLine(pair.GetProperty("version").GetString());
        var job = await manager.ApplyAsync();
        var jobId = job.GetProperty("jobId").GetString()!;
        for (var attempt = 0; attempt < 120; attempt++)
        {
            var result = (await manager.JobAsync(jobId)).GetProperty("job");
            var state = result.GetProperty("state").GetString();
            if (state is "succeeded" or "failed" or "rolled_back" or "blocked")
            {
                Console.WriteLine(state);
                if (state != "succeeded") throw new InvalidOperationException(result.ToString());
                break;
            }
            await Task.Delay(250);
            if (attempt == 119) throw new TimeoutException("Update did not finish.");
        }
        if (args[0] == "update-log")
        {
            await manager.StatusAsync();
            await manager.StatusAsync();
        }
    }
    await manager.StopAsync();
    return;
}

var key = Environment.GetEnvironmentVariable("NPI_TEST_CONTROL_KEY")
          ?? throw new InvalidOperationException("Missing test key.");
var client = new ControlClient(args[0], key);
var response = await client.SendAsync(new { operation = "status" }, TimeSpan.FromSeconds(10));
Console.WriteLine(response.GetProperty("received").GetString());
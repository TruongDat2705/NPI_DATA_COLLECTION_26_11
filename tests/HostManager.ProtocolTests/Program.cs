using Npi.HostManager.Core;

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

if (args[0] is "lifecycle" or "update")
{
    using var manager = new HostService(args[1], args[2], args[3]);
    await manager.StartAsync();
    var status = await manager.StatusAsync();
    Console.WriteLine(status.GetProperty("ready").GetBoolean() ? "ready" : "not-ready");
    if (args[0] == "update")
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
    }
    await manager.StopAsync();
    return;
}

var key = Environment.GetEnvironmentVariable("NPI_TEST_CONTROL_KEY")
          ?? throw new InvalidOperationException("Missing test key.");
var client = new ControlClient(args[0], key);
var response = await client.SendAsync(new { operation = "status" }, TimeSpan.FromSeconds(10));
Console.WriteLine(response.GetProperty("received").GetString());
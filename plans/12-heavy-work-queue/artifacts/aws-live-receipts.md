# Raw answers from AWS after the live run (account, bucket and machine ids removed)

```
asked 2026-12-28T05:54:37Z, code 5ab07d9 ran on the machine

$ describe-auto-scaling-groups
{
    "Desired": 0,
    "Max": 1,
    "Instances": []
}
$ describe-scaling-activities
2026-12-28T05:06:16.377000+00:00	2026-12-28T05:06:58+00:00	Successful	Terminating EC2 instance: <machine 3>
2026-12-28T04:19:45.964000+00:00	2026-12-28T04:19:50+00:00	Successful	Launching a new EC2 instance: <machine 3>
2026-12-28T03:21:02.473000+00:00	2026-12-28T03:21:44+00:00	Successful	Terminating EC2 instance: <machine 2>
2026-12-28T03:19:42.836000+00:00	2026-12-28T03:19:47+00:00	Successful	Launching a new EC2 instance: <machine 2>
2026-12-28T02:22:39.674000+00:00	2026-12-28T02:27:02+00:00	Successful	Terminating EC2 instance: <machine 1>
2026-12-28T02:22:29.329000+00:00	2026-12-28T02:22:29+00:00	Successful	Executing scheduled action heavy-end
2026-12-28T02:12:40.012000+00:00	2026-12-28T02:12:44+00:00	Successful	Launching a new EC2 instance: <machine 1>
$ describe-instances, tag heavy-runner
<machine 3>	terminated	2026-12-28T04:19:45+00:00
$ describe-volumes, number created since 2026-12-28T02:00Z
0
$ s3 ls --recursive
2026-12-28 12:19:42        377 hours.json
2026-12-28 12:33:59      51712 results/15dfcef1/out
2026-12-28 12:33:59       1147 results/15dfcef1/result.json
2026-12-28 12:25:56      12689 results/8dc0990a/out
2026-12-28 12:25:57       1137 results/8dc0990a/result.json
2026-12-28 12:29:57      56013 results/bac2d75d/out
2026-12-28 12:29:58       1139 results/bac2d75d/result.json
2026-12-28 12:36:10     229172 results/fcfe6ba7/out
2026-12-28 12:36:11       1091 results/fcfe6ba7/result.json
$ heavy.py result 8dc0990a   (read 2026-12-28 after 05:07:40Z, machine gone)
heavy: job 8dc0990a on aws: the command exited 0 (waited 0s, setup 20s, ran 132s, peak 1272 MB)
ba8c360b804451473d3598f5f40d090ee78bf671febd5edd57ce8c966577add0
$ heavy.py result bac2d75d   (read 2026-12-28 after 05:07:40Z, machine gone)
heavy: job bac2d75d on aws: the command exited 0 (waited 0s, setup 14s, ran 347s, peak 3532 MB)
b25e4eddccb47ba758ceda28567982fb371ec3db5eb878bb779b3ac852f0f601
$ heavy.py result 15dfcef1   (read 2026-12-28 after 05:07:40Z, machine gone)
heavy: job 15dfcef1 on aws: the command exited 0 (waited 0s, setup 6s, ran 200s, peak 1703 MB)
e096f100641d96e13bc6caf9e2adcbdc446ac67c8469528fe645e7d31fe9de27
$ heavy.py result fcfe6ba7   (read 2026-12-28 after 05:07:40Z, machine gone)
heavy: job fcfe6ba7 on aws: the command exited 0 (waited 0s, setup 1s, ran 206s, peak 5084 MB)
6cc974d95c0fb30056d8b6c42a1ec54b944e9385232f482d531194e946fcc9a3
```

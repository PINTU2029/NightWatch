# Traffic surge from one client

Symptoms: requests per second jump with no deploy that explains it. Latency may rise on the busiest route.

Check traffic_by_client. If one client sends most of the traffic, block it. If the growth is spread evenly it may be real demand, so scale up instead.

output "ssh_command" {
  description = "Command to SSH into the EC2 Docker host"
  value       = "ssh -i ~/.ssh/id_rsa ec2-user@${aws_instance.docker_host.public_ip}"
}

output "ip_address" {
  value       = "ipdamaquina${aws_instance.docker_host.public_ip}ipdamaquina"
}

output "url" {
  value       = "http://${aws_instance.docker_host.public_ip}"
}
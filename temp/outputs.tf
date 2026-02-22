output "instance_id" {
  value = aws_instance.builder.id
}

output "public_ip" {
  value = aws_instance.builder.public_ip
}

output "ssh_command" {
  value = "ssh -o IdentitiesOnly=yes -i ${var.key_name}.pem ubuntu@${aws_instance.builder.public_ip}"
}

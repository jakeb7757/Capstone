# Import the dataset
Exam2Data1<-read.csv(file.choose(),header=T)
# Correlation matrix
cor(Exam2Data1)
# Normalize chemical attributes for clustering
# Install and use the library clusterSim for data normalization
install.packages("clusterSim")
library(clusterSim)
# different from Lab 9, here we normalize the first six columns using data.Normalization
# function with type=n=4, meaning unitization with zero minimum
Exam2Data1[1:6]<-data.Normalization(Exam2Data1[1:6],type="n4",normalization ="column")
# Set random seed
set.seed(123)
# Build k-means clustering model
kcluster<-kmeans(Exam2Data1,3,nstart=100)
# Show the result
kcluster
# Generate a dataframe for size and centroid of each cluster
data.frame(kcluster$size,kcluster$centers)
# Generate a new column called klabel to save the cluster in the dataset
Exam2Data1$klabel<-kcluster$cluster
# Calculate average quality for each cluster
avgQuality <- aggregate(quality ~ klabel, data = Exam2Data1, FUN = mean)

# Display the averages
print(avgQuality)

# Generate bar chart
barplot(avgQuality$quality,
        names.arg = avgQuality$klabel,
        main = "Average Quality Rating by Cluster",
        xlab = "Cluster",
        ylab = "Average Quality Rating",
        col = "steelblue",
        ylim = c(0, max(avgQuality$quality) * 1.2))
# Perform ANOVA analysis
summary(aov(quality ~ factor(klabel), data=Exam2Data1))
# Use hclust for hierarchical clustering
clusters<-hclust(dist(Exam2Data1[, 1:7]))
# Cut the dendrogram to 3
clusterCut<-cutree(clusters, 3)
# Display dendrogram
plot(clusters)
# Generate a table to show the size of each cluster
table(clusterCut)
# Generate a new column hlabel to save the cluster in the dataset
Exam2Data1$hlabel<-clusterCut
# Average quality for hcluster
avgQuality <- aggregate(quality ~ hlabel, data = Exam2Data1, FUN = mean)

# Display the averages
print(avgQuality)

# Generate bar chart
barplot(avgQuality$quality,
        names.arg = avgQuality$hlabel,
        main = "Average Quality Rating by Cluster",
        xlab = "Cluster",
        ylab = "Average Quality Rating",
        col = "steelblue",
        ylim = c(0, max(avgQuality$quality) * 1.2))
# Perform ANOVA analysis
summary(aov(quality ~ factor(hlabel), data=Exam2Data1))
# Export as csv
write.csv(Exam2Data1, file="Exam2.csv")
